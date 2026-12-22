"""The ws inbox: the MCP server ws starts with each session it forks or resumes, over stdio, which pushes the
requests left for the session into it while it runs (a channel, `notifications/claude/channel`).
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
from pathlib import Path

from . import channel, requests, sessions
from ..lib.files import atomic_write
from .place import ClaudeError, Place, stem
from .registry import load

CHANNEL = 'ws-inbox'
# Claude Code names a plugin's channel `plugin:<plugin>:<server>`, so the source is named, not quoted whole.
ARRIVE = (f'Requests other sessions leave for you while you run arrive as <channel> events whose source names '
          f'{CHANNEL}, already marked taken. ')
CLOSE = ('Close it as its text says: `ws claude request --done <id>` once its work is done, '
         '`ws claude request --decline <id> --reason "<why>"` if it will not be done.')
NOTICE = ARRIVE + requests.PROPOSE + CLOSE


def notice(place: Place, session_id: str) -> str:
    """The channel's instructions for a session: NOTICE, or the task's way of asking for a fork on a task. A registry
    that does not read gives NOTICE, so the inbox still starts."""
    try:
        fork = load(place.registry_file)['forks'].get(session_id)
    except (OSError, ValueError, KeyError, ClaudeError):
        return NOTICE
    return ARRIVE + requests.handling(place, fork) + CLOSE


def channel_on(place: Place) -> bool:
    """claude.channel of the workspace's .ws/config, on unless false: the sessions ws starts carry the ws inbox."""
    return place.conf.get('claude.channel', 'true').strip().lower() not in ('false', 'no', 'off', '0')


def channel_args(place: Place, session_id: str) -> tuple[list[str], dict[str, str]]:
    """(the claude arguments that give a session its inbox, the environment they need), both empty when
    claude.channel is off. Where the user allowed the plugin ws-inbox@ws (channel.ready), it is the server, with no
    question at the start; the environment tells it the session and the Claude Code it is for, the process this one
    turns into (run_exec). Elsewhere the server comes on the command line (--mcp-config with the JSON itself, so no
    workspace holds a .mcp.json and no file is left), with --dangerously-load-development-channels, which a channel
    that is not on Claude Code's allowlist needs and the user confirms at every start. These options take several
    values, so they go before every other argument, or they would swallow the prompt. Claude Code's newer MCP
    handshake registers no channel: MCP_PROTOCOL_NEGOTIATION=legacy, unless set already, for the session and its
    servers."""
    if not channel_on(place):
        return [], {}
    environ = {} if 'MCP_PROTOCOL_NEGOTIATION' in place.context.environ else {'MCP_PROTOCOL_NEGOTIATION': 'legacy'}
    if channel.ready(place.context, place.root):
        environ.update(WS_INBOX_SESSION=session_id, WS_INBOX_ROOT=str(place.root), WS_INBOX_CLAUDE=str(os.getpid()))
        return ['--channels', f'plugin:{channel.ID}'], environ
    command = place.context.tool / 'bin' / 'ws'
    config = {'mcpServers': {CHANNEL: {'command': str(command),
                                       'args': ['-C', str(place.root), 'claude', 'inbox', session_id]}}}
    return (['--mcp-config', json.dumps(config, separators=(',', ':')),
             '--dangerously-load-development-channels', f'server:{CHANNEL}'], environ)


def marker(place: Place, session_id: str) -> Path:
    """The file a live inbox keeps while it runs, holding its pid: <requests>/.inboxes/<session-id>."""
    return place.requests_dir / '.inboxes' / session_id


def has_channel(place: Place, info: dict) -> bool:
    """True when a running session has a live ws inbox: the inbox's file names a process alive now and started by
    the session's Claude Code (a child, or further down). A declined warning, an inbox that failed or ended, or a
    session started by hand has none."""
    try:
        session, inbox = int(info['pid']), int(marker(place, info['sessionId']).read_text().strip())
        os.kill(inbox, 0)
    except (OSError, ValueError, KeyError, TypeError):
        return False
    pid = inbox
    for _ in range(16):
        if pid == session:
            return True
        pid = sessions.parent_pid(pid)
        if not pid or pid <= 1:
            return False
    return False


def requests_folder(place: Place, session_id: str) -> Path | None:
    """The requests folder of a session, by the name it has now (a fork's, else its live name), or None."""
    name = requests.name_of(place, session_id)
    return place.requests_dir / stem(name) if name else None


def serve(place: Place, session_id: str, stdin=None, stdout=None, stderr=None) -> None:
    """Runs the inbox until stdin closes. Each pending request left for the session, before or after the inbox
    started, is taken (strictly: of the start hook and the inbox, the one that moves it from pending to taken hands it
    over) and pushed into it; a push that does not go out puts it back to pending. A pass that fails (sessions.json
    read while written) is reported on stderr and the next one goes on. The folder is looked up again at each pass,
    so a rename follows. While it runs, the inbox keeps its pid in marker(), which has_channel checks."""
    stdin, stdout, stderr = stdin or sys.stdin, stdout or sys.stdout, stderr or sys.stderr
    lock = threading.Lock()
    mark = marker(place, session_id)

    def send(message):
        with lock:
            stdout.write(json.dumps(message) + '\n')
            stdout.flush()

    def push_pending():
        """One pass; False once a push did not go out (the session's end of the pipe is gone)."""
        folder = requests_folder(place, session_id)
        for path in sorted(folder.glob('*.md')) if folder and folder.is_dir() else ():
            if path.name.startswith('.'):
                continue
            request = requests.as_object(place, path)
            if not request or request['state'] != 'pending' or not requests.take(place, path, session_id):
                continue
            try:
                send({'jsonrpc': '2.0', 'method': 'notifications/claude/channel',
                      'params': {'content': requests.line(request),
                                 'meta': {'request_id': request['id'], 'from': request.get('from') or 'the user'}}})
            except (OSError, ValueError):
                requests.put_back(place, path, session_id)
                return False
        return True

    def watch():
        while True:
            try:
                if not push_pending():
                    return
            except Exception as error:  # one bad pass never ends the inbox
                print(f'ws inbox: a pass failed: {error!r}', file=stderr, flush=True)
            time.sleep(float(place.env('WS_INBOX_POLL', '1')))

    try:
        for text in stdin:
            try:
                message = json.loads(text)
            except json.JSONDecodeError:
                continue
            if not isinstance(message, dict):
                continue
            method, mid = message.get('method'), message.get('id')
            if mid is None:
                continue
            if method == 'initialize':
                send({'jsonrpc': '2.0', 'id': mid, 'result': {
                    'protocolVersion': (message.get('params') or {}).get('protocolVersion', '2024-11-05'),
                    'capabilities': {'experimental': {'claude/channel': {}}},
                    'serverInfo': {'name': CHANNEL, 'version': '1'}, 'instructions': notice(place, session_id)}})
                try:
                    atomic_write(mark, f'{os.getpid()}\n')
                except OSError as error:  # no file: has_channel refuses requests, the start hook still hands them over
                    print(f'ws inbox: cannot write {mark}: {error}', file=stderr, flush=True)
                threading.Thread(target=watch, daemon=True).start()
            elif method == 'ping':
                send({'jsonrpc': '2.0', 'id': mid, 'result': {}})
            elif method in ('tools/list', 'prompts/list', 'resources/list'):
                send({'jsonrpc': '2.0', 'id': mid, 'result': {method.split('/')[0]: []}})
            else:
                send({'jsonrpc': '2.0', 'id': mid, 'error': {'code': -32601, 'message': f'no method {method}'}})
    finally:
        try:
            if mark.read_text().strip() == str(os.getpid()):
                mark.unlink()
        except OSError:
            pass
