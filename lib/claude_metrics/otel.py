"""A local OpenTelemetry receiver: OTLP over HTTP, JSON, Python's standard library.

Keeps every `api_request` and `api_error` event of a `ws` session, with all its attributes but the account's ids
(`user.*`, `organization.*`), in the instance's `raw/otel/<day>.jsonl`. A `ws` session is one the `ws` plugin's hook
ran in (`common.mark_session`): the telemetry variables are in the user's settings, so every session of the machine
sends its events here, and the others are dropped unwritten. The hook runs at `SessionStart`, before a session's
first API request, and events are sent in batches after that. Claude Code sends the logs to
`<endpoint>/v1/logs`; any other path is answered and dropped.
"""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import common

EVENTS = ('api_request', 'api_error')
DROP_PREFIXES = ('user.', 'organization.')


def value_of(v):
    """An OTLP AnyValue as plain JSON."""
    if not isinstance(v, dict) or not v:
        return v
    kind, inner = next(iter(v.items()))
    if kind == 'arrayValue':
        return [value_of(x) for x in inner.get('values', [])]
    if kind == 'kvlistValue':
        return {kv['key']: value_of(kv.get('value')) for kv in inner.get('values', [])}
    if kind in ('intValue',) and isinstance(inner, str):
        return int(inner)
    return inner


def events_of(body):
    """The records to keep from one OTLP logs request."""
    for res in body.get('resourceLogs', []):
        resource = {a['key']: value_of(a.get('value')) for a in (res.get('resource') or {}).get('attributes', [])}
        for scope in res.get('scopeLogs', []):
            for rec in scope.get('logRecords', []):
                attrs = {a['key']: value_of(a.get('value')) for a in rec.get('attributes', [])}
                if attrs.get('event.name') not in EVENTS or not common.is_marked(attrs.get('session.id')):
                    continue
                kept = {k: v for k, v in attrs.items() if not k.startswith(DROP_PREFIXES)}
                kept['service.version'] = resource.get('service.version')
                yield {'time': common.now(), **kept}


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        try:
            length = int(self.headers.get('Content-Length', 0))
            body = json.loads(self.rfile.read(length) or b'{}')
            if self.path.rstrip('/').endswith('/v1/logs'):
                for event in events_of(body):
                    common.append(common.instance_metrics(), 'otel', event)
        except Exception as error:
            self.log_error('dropped a request: %s', error)
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(b'{}')

    def log_message(self, *args):
        pass


def serve(port=4318, host='127.0.0.1'):
    ThreadingHTTPServer((host, port), Handler).serve_forever()
