"""`claude-metrics build`: the normalized tables, from raw/ only.

Every table is dropped and built again, so a second build from the same raw/ gives the same tables. A reply is
written as several transcript lines repeating its usage, one per content block: its tokens are counted once per
message id. The eval runs (`raw/eval/`) go into tables of their own and are never counted among the sessions.
"""
import json
import os
import re
import sqlite3
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from . import common

SCHEMA = """
CREATE TABLE sessions (
  session_id TEXT PRIMARY KEY, name TEXT, workspace TEXT, metrics TEXT, project TEXT, kind TEXT,
  entrypoint TEXT, goal TEXT, handoff TEXT, handoff_version TEXT, own_from_time TEXT, own_from_line INTEGER,
  first_time TEXT, last_time TEXT, own_first_time TEXT, model TEXT, version TEXT, cwd TEXT,
  replies INTEGER, turns INTEGER, cost_usd_reported REAL, transcript TEXT);
CREATE TABLE messages (
  session_id TEXT, agent_id TEXT, line INTEGER, uuid TEXT, msg_id TEXT, role TEXT, kind TEXT, sender TEXT,
  time TEXT, end_time TEXT, inherited INTEGER, model TEXT, chars INTEGER, input_tokens INTEGER,
  output_tokens INTEGER, cache_read_tokens INTEGER, cache_write_tokens INTEGER, cache_write_1h_tokens INTEGER,
  context_tokens INTEGER, turn INTEGER);
CREATE TABLE turns (
  session_id TEXT, turn INTEGER, line INTEGER, uuid TEXT, trigger TEXT, sender TEXT, inherited INTEGER,
  start_time TEXT, end_time TEXT, replies INTEGER, tool_calls INTEGER, subagents INTEGER, input_tokens INTEGER,
  output_tokens INTEGER, cache_read_tokens INTEGER, cache_write_tokens INTEGER, cost_usd REAL,
  five_hour_before REAL, five_hour_after REAL, seven_day_before REAL, seven_day_after REAL, context_end INTEGER,
  PRIMARY KEY (session_id, turn));
CREATE TABLE tool_calls (
  session_id TEXT, agent_id TEXT, tool_use_id TEXT, msg_id TEXT, time TEXT, result_time TEXT, name TEXT,
  target TEXT, is_error INTEGER, inherited INTEGER, turn INTEGER);
CREATE TABLE compactions (
  session_id TEXT, time TEXT, trigger TEXT, pre_tokens INTEGER, post_tokens INTEGER, duration_ms INTEGER,
  inherited INTEGER);
CREATE TABLE subagents (
  session_id TEXT, agent_id TEXT, agent_type TEXT, description TEXT, first_time TEXT, last_time TEXT,
  replies INTEGER, input_tokens INTEGER, output_tokens INTEGER, cache_read_tokens INTEGER,
  cache_write_tokens INTEGER, inherited INTEGER, turn INTEGER);
CREATE TABLE usage_samples (
  time TEXT, session_id TEXT, model TEXT, five_hour REAL, five_hour_resets_at INTEGER, seven_day REAL,
  seven_day_resets_at INTEGER, context_pct REAL, context_size INTEGER, cost_usd REAL);
CREATE TABLE api_requests (
  time TEXT, session_id TEXT, prompt_id TEXT, model TEXT, query_source TEXT, input_tokens INTEGER,
  output_tokens INTEGER, cache_read_tokens INTEGER, cache_write_tokens INTEGER, cost_usd REAL, duration_ms INTEGER,
  event TEXT);
CREATE TABLE hook_events (time TEXT, session_id TEXT, event TEXT, detail TEXT);
CREATE TABLE ws_events (time TEXT, session_id TEXT, event TEXT, name TEXT, workspace TEXT, data TEXT);
CREATE TABLE eval_runs (
  path TEXT PRIMARY KEY, session_id TEXT, model TEXT, cwd TEXT, replies INTEGER, num_turns INTEGER,
  duration_ms INTEGER, cost_usd REAL, input_tokens INTEGER, output_tokens INTEGER, cache_read_tokens INTEGER,
  cache_write_tokens INTEGER, is_error INTEGER);
CREATE TABLE eval_usage (path TEXT, line INTEGER, five_hour REAL, five_hour_resets_at INTEGER, seven_day REAL,
  seven_day_resets_at INTEGER);
CREATE TABLE build_info (key TEXT PRIMARY KEY, value TEXT);
"""

HARNESS_STARTS = ('<system-reminder>', 'This session is being continued', 'Base directory for this skill:',
                  '<command-name>', '<local-command', '<command-message>', 'Caveat:')


def ts(value):
    """A time as ISO UTC text, from ISO text or epoch milliseconds."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value / 1000, timezone.utc).isoformat(timespec='milliseconds').replace(
            '+00:00', 'Z')
    text = str(value)
    if len(text) == 24 and text.endswith('Z'):
        return text
    try:
        moment = datetime.fromisoformat(text.replace('Z', '+00:00'))
    except ValueError:
        return text
    if moment.tzinfo is None:
        moment = moment.astimezone()
    return moment.astimezone(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z')


def text_of(content):
    if isinstance(content, str):
        return content
    return '\n'.join(b.get('text', '') for b in content or [] if isinstance(b, dict) and b.get('type') == 'text')


def classify_user(rec):
    """(kind, sender) of a user-role record: a prompt that starts a turn, or something inside one."""
    content = (rec.get('message') or {}).get('content')
    if isinstance(content, list) and any(isinstance(b, dict) and b.get('type') == 'tool_result' for b in content):
        return 'tool_result', None
    origin = rec.get('origin') or {}
    if origin.get('kind') == 'peer':
        return ('agent', 'subagent') if origin.get('senderTaskId') else ('peer', origin.get('name') or 'peer')
    if origin.get('kind') == 'task-notification':
        return 'notification', 'harness'
    if rec.get('isCompactSummary'):
        return 'compact_summary', 'harness'
    if rec.get('isMeta'):
        return 'meta', 'harness'
    text = text_of(content)
    if not text.strip():
        return 'empty', None
    if origin.get('kind') == 'human' and not text.lstrip().startswith(HARNESS_STARTS[1:]):
        return 'user', 'user'
    found = re.search(r'<cross-session-message[^>]*from-name="([^"]+)"', text)
    if found:
        return 'peer', found.group(1)
    if '<agent-message' in text:
        return 'agent', 'subagent'
    if '<task-notification>' in text:
        return 'notification', 'harness'
    if text.lstrip().startswith(HARNESS_STARTS):
        return 'harness', 'harness'
    if rec.get('promptSource') == 'sdk':
        return 'sdk', 'ws'
    return 'user', 'user'


TURN_TRIGGERS = ('user', 'peer', 'agent', 'notification', 'sdk')


def command_word(command):
    """The command a shell line runs: the first word that is not `cd`, a variable or `time`."""
    for part in re.split(r'&&|\|\||;|\n|\|', command):
        words = [w for w in part.split() if not re.match(r'^[A-Za-z_][A-Za-z0-9_]*=', w) and w != 'time']
        if words and words[0] not in ('cd', 'export', 'set', '('):
            return Path(words[0]).name if '/' in words[0] else words[0]
    return None


def tool_target(block):
    """What a tool call acted on, without its text: the skill, the subagent, the peer, the command's first word."""
    data = block.get('input') or {}
    name = block.get('name')
    if name == 'Skill':
        return data.get('skill')
    if name in ('Agent', 'Task'):
        return data.get('subagent_type') or 'agent'
    if name == 'SendMessage':
        return data.get('to')
    if name == 'Bash':
        return command_word(data.get('command') or '')
    if name in ('Read', 'Write', 'Edit', 'NotebookEdit'):
        return data.get('file_path')
    return None


class Registry:
    """What the `ws` sessions registries say of each session: its name, goal, handoff, when a fork was made."""

    def __init__(self):
        self.by_id = {}
        for name, root in common.workspaces():
            path = root / '.claude' / 'sessions.json'
            try:
                data = json.loads(path.read_text())
            except (OSError, json.JSONDecodeError):
                continue
            for ep_name, ep in (data.get('entrypoints') or {}).items():
                if ep.get('id'):
                    self.by_id[ep['id']] = {'name': ep_name, 'workspace': name, 'kind': 'entrypoint'}
            for sid, fork in (data.get('forks') or {}).items():
                self.by_id[sid] = {'name': fork.get('name'), 'workspace': name, 'kind': 'fork',
                                   'entrypoint': fork.get('entrypoint'), 'goal': fork.get('goal'),
                                   'handoff': fork.get('handoff'), 'own_from_time': ts(fork.get('created'))}


class Builder:
    def __init__(self, db):
        self.db = db
        self.registry = Registry()
        self.ws_events = {}

    def insert(self, table, row):
        keys = ', '.join(row)
        marks = ', '.join('?' for _ in row)
        self.db.execute(f'INSERT OR REPLACE INTO {table} ({keys}) VALUES ({marks})', list(row.values()))

    # -- sources other than transcripts

    def load_ws(self, metrics):
        for path in sorted((metrics / 'raw' / 'ws').glob('*.jsonl*')):
            for _, rec in common.read_jsonl(path):
                self.insert('ws_events', {'time': ts(rec.get('time')), 'session_id': rec.get('session'),
                                          'event': rec.get('event'), 'name': rec.get('name'),
                                          'workspace': rec.get('workspace'), 'data': json.dumps(rec)})
                self.ws_events.setdefault(rec.get('session'), []).append(rec)

    def load_statusline(self, metrics):
        for path in sorted((metrics / 'raw' / 'statusline').glob('*.jsonl*')):
            for _, rec in common.read_jsonl(path):
                limits = rec.get('rate_limits') or {}
                five, seven = limits.get('five_hour') or {}, limits.get('seven_day') or {}
                context = rec.get('context_window') or {}
                self.insert('usage_samples', {
                    'time': ts(rec.get('time')), 'session_id': rec.get('session_id'),
                    'model': (rec.get('model') or {}).get('id'), 'five_hour': five.get('used_percentage'),
                    'five_hour_resets_at': five.get('resets_at'), 'seven_day': seven.get('used_percentage'),
                    'seven_day_resets_at': seven.get('resets_at'), 'context_pct': context.get('used_percentage'),
                    'context_size': context.get('context_window_size'),
                    'cost_usd': (rec.get('cost') or {}).get('total_cost_usd')})

    def load_hooks(self, metrics):
        for path in sorted((metrics / 'raw' / 'hooks').glob('*.jsonl*')):
            for _, rec in common.read_jsonl(path):
                detail = {k: v for k, v in rec.items() if k not in ('time', 'session', 'event', 'transcript_path',
                                                                     'cwd')}
                self.insert('hook_events', {'time': ts(rec.get('time')), 'session_id': rec.get('session'),
                                            'event': rec.get('event'), 'detail': json.dumps(detail)})

    def load_otel(self, metrics):
        for path in sorted((metrics / 'raw' / 'otel').glob('*.jsonl*')):
            for _, rec in common.read_jsonl(path):
                def num(key):
                    value = rec.get(key)
                    try:
                        return float(value) if key == 'cost_usd' else int(value)
                    except (TypeError, ValueError):
                        return None
                self.insert('api_requests', {
                    'time': ts(rec.get('event.timestamp') or rec.get('time')), 'session_id': rec.get('session.id'),
                    'prompt_id': rec.get('prompt.id'), 'model': rec.get('model'),
                    'query_source': rec.get('query_source'), 'input_tokens': num('input_tokens'),
                    'output_tokens': num('output_tokens'), 'cache_read_tokens': num('cache_read_tokens'),
                    'cache_write_tokens': num('cache_creation_tokens'), 'cost_usd': num('cost_usd'),
                    'duration_ms': num('duration_ms'), 'event': rec.get('event.name', 'api_request')})

    def load_eval(self, metrics):
        for path in sorted((metrics / 'raw' / 'eval').rglob('stream.jsonl')):
            run = {'path': str(path), 'replies': 0}
            usage, replies = {}, {}
            for number, rec in common.read_jsonl(path):
                kind = rec.get('type')
                if kind == 'system' and rec.get('subtype') == 'init':
                    run.update(session_id=rec.get('session_id'), model=rec.get('model'), cwd=rec.get('cwd'))
                elif kind == 'assistant':
                    msg = rec.get('message') or {}
                    replies[msg.get('id')] = msg.get('usage') or {}
                elif kind == 'result':
                    usage = rec.get('usage') or {}
                    run.update(num_turns=rec.get('num_turns'), duration_ms=rec.get('duration_ms'),
                               cost_usd=rec.get('total_cost_usd'), is_error=int(bool(rec.get('is_error'))))
                elif kind == 'rate_limit_event':
                    windows = (rec.get('rate_limit_info') or {}).get('unifiedWindows') or {}
                    five, seven = windows.get('five_hour') or {}, windows.get('seven_day') or {}
                    self.insert('eval_usage', {
                        'path': str(path), 'line': number,
                        'five_hour': None if five.get('utilization') is None else five['utilization'] * 100,
                        'five_hour_resets_at': five.get('resetsAt'),
                        'seven_day': None if seven.get('utilization') is None else seven['utilization'] * 100,
                        'seven_day_resets_at': seven.get('resetsAt')})
            run.update(replies=len(replies), input_tokens=usage.get('input_tokens'),
                       output_tokens=usage.get('output_tokens'),
                       cache_read_tokens=usage.get('cache_read_input_tokens'),
                       cache_write_tokens=usage.get('cache_creation_input_tokens'))
            self.insert('eval_runs', run)

    # -- transcripts

    def own_from(self, session_id, info):
        """When and from which line a session's own part starts: a fork begins with its entrypoint's setup."""
        for event in self.ws_events.get(session_id, []):
            if event.get('event') == 'fork':
                return ts(event.get('time')), event.get('inherited_lines')
        if info.get('kind') == 'fork':
            return info.get('own_from_time'), None
        return None, None

    def walk(self, records, session_id, agent_id, own_time, own_line, cursor):
        """Rows of one transcript's records; `cursor` carries the turn state from the main thread to subagents."""
        replies = {}
        for line, rec in records:
            kind = rec.get('type')
            when = ts(rec.get('timestamp'))
            inherited = int(bool((own_line is not None and line < own_line)
                                 or (own_line is None and own_time and when and when < own_time)))
            if kind == 'user':
                ukind, sender = classify_user(rec)
                content = (rec.get('message') or {}).get('content')
                if ukind == 'tool_result':
                    for block in content:
                        if isinstance(block, dict) and block.get('type') == 'tool_result':
                            cursor['results'][block.get('tool_use_id')] = (when, int(bool(block.get('is_error'))))
                    continue
                if agent_id is None and ukind in TURN_TRIGGERS:
                    cursor['turn'] += 1
                    cursor['turns'].append({'session_id': session_id, 'turn': cursor['turn'], 'line': line,
                                            'uuid': rec.get('uuid'), 'trigger': ukind, 'sender': sender,
                                            'inherited': inherited, 'start_time': when})
                self.insert('messages', {'session_id': session_id, 'agent_id': agent_id, 'line': line,
                                         'uuid': rec.get('uuid'), 'role': 'user', 'kind': ukind, 'sender': sender,
                                         'time': when, 'inherited': inherited, 'chars': len(text_of(content)),
                                         'turn': cursor['turn']})
            elif kind == 'assistant':
                msg = rec.get('message') or {}
                key = msg.get('id') or rec.get('uuid')
                reply = replies.get(key)
                if reply is None:
                    reply = replies[key] = {'session_id': session_id, 'agent_id': agent_id, 'line': line,
                                            'uuid': rec.get('uuid'), 'msg_id': msg.get('id'), 'role': 'assistant',
                                            'kind': 'reply', 'sender': 'claude', 'time': when,
                                            'inherited': inherited, 'model': msg.get('model'), 'chars': 0,
                                            'turn': cursor['turn'], 'usage': {}}
                reply['end_time'] = when
                for field, value in (msg.get('usage') or {}).items():
                    if isinstance(value, int):
                        reply['usage'][field] = max(reply['usage'].get(field, 0), value)
                if (msg.get('usage') or {}).get('cache_creation'):
                    reply['usage']['_1h'] = (msg['usage']['cache_creation'] or {}).get('ephemeral_1h_input_tokens')
                for block in msg.get('content') or []:
                    if not isinstance(block, dict):
                        continue
                    if block.get('type') == 'text':
                        reply['chars'] += len(block.get('text', ''))
                    elif block.get('type') == 'tool_use':
                        cursor['calls'].append({'session_id': session_id, 'agent_id': agent_id,
                                                'tool_use_id': block.get('id'), 'msg_id': msg.get('id'),
                                                'time': when, 'name': block.get('name'),
                                                'target': tool_target(block), 'inherited': inherited,
                                                'turn': cursor['turn']})
            elif kind == 'attachment' and (rec.get('attachment') or {}).get('type') == 'queued_command':
                att = rec['attachment']
                qkind, sender = classify_user({'origin': att.get('origin'), 'message': {'content': att.get('prompt')}})
                self.insert('messages', {'session_id': session_id, 'agent_id': agent_id, 'line': line,
                                         'uuid': rec.get('uuid'), 'role': 'user', 'kind': f'queued_{qkind}',
                                         'sender': sender, 'time': when, 'inherited': inherited,
                                         'chars': len(att.get('prompt') or '') if isinstance(att.get('prompt'), str)
                                         else None, 'turn': cursor['turn']})
            elif kind == 'system' and rec.get('subtype') == 'compact_boundary' and agent_id is None:
                meta = rec.get('compactMetadata') or {}
                self.insert('compactions', {'session_id': session_id, 'time': when, 'trigger': meta.get('trigger'),
                                            'pre_tokens': meta.get('preTokens'), 'post_tokens': meta.get('postTokens'),
                                            'duration_ms': meta.get('durationMs'), 'inherited': inherited})
            elif kind == 'cost-state' and agent_id is None:
                cursor['cost'] = rec.get('totalCostUSD')
            if kind in ('user', 'assistant') and rec.get('version'):
                cursor['version'] = rec['version']
            if rec.get('cwd') and not cursor.get('cwd'):
                cursor['cwd'] = rec['cwd']
        for reply in replies.values():
            usage = reply.pop('usage')
            reply.update(input_tokens=usage.get('input_tokens', 0), output_tokens=usage.get('output_tokens', 0),
                         cache_read_tokens=usage.get('cache_read_input_tokens', 0),
                         cache_write_tokens=usage.get('cache_creation_input_tokens', 0),
                         cache_write_1h_tokens=usage.get('_1h'))
            reply['context_tokens'] = (reply['input_tokens'] + reply['cache_read_tokens']
                                       + reply['cache_write_tokens'])
            self.insert('messages', reply)
        return replies

    def load_transcripts(self, roots):
        """Every session once: a session copied into two metrics folders is read from its longest copy."""
        names = {root / 'metrics': name for name, root in common.workspaces()}
        chosen = {}
        for metrics in roots:
            for path in (metrics / 'raw' / 'transcripts').glob('*/*.jsonl'):
                best = chosen.get(path.stem)
                if best is None or path.stat().st_size > best[1].stat().st_size:
                    chosen[path.stem] = (metrics, path)
        for metrics, path in sorted(chosen.values(), key=lambda item: str(item[1])):
            workspace = names.get(metrics)
            session_id = path.stem
            info = self.registry.by_id.get(session_id, {})
            own_time, own_line = self.own_from(session_id, info)
            cursor = {'turn': 0, 'turns': [], 'calls': [], 'results': {}}
            records = list(common.read_jsonl(path))
            replies = self.walk(records, session_id, None, own_time, own_line, cursor)
            subagent_dir = path.with_suffix('') / 'subagents'
            for sub in sorted(subagent_dir.glob('agent-*.jsonl')) if subagent_dir.is_dir() else []:
                agent_id = sub.stem[len('agent-'):]
                meta_path = sub.with_suffix('.meta.json')
                try:
                    meta = json.loads(meta_path.read_text()) if meta_path.exists() else {}
                except json.JSONDecodeError:
                    meta = {}
                sub_records = list(common.read_jsonl(sub))
                times = [ts(r.get('timestamp')) for _, r in sub_records if r.get('timestamp')]
                first = min(times) if times else None
                turn = sum(1 for t in cursor['turns'] if first and t['start_time'] and t['start_time'] <= first)
                sub_cursor = {'turn': turn, 'turns': [], 'calls': cursor['calls'], 'results': cursor['results']}
                sub_replies = self.walk(sub_records, session_id, agent_id, own_time, None, sub_cursor)
                rows = list(sub_replies.values())
                self.insert('subagents', {
                    'session_id': session_id, 'agent_id': agent_id, 'agent_type': meta.get('agentType'),
                    'description': meta.get('description'), 'first_time': first,
                    'last_time': max(times) if times else None, 'replies': len(rows),
                    'input_tokens': sum(r['input_tokens'] for r in rows),
                    'output_tokens': sum(r['output_tokens'] for r in rows),
                    'cache_read_tokens': sum(r['cache_read_tokens'] for r in rows),
                    'cache_write_tokens': sum(r['cache_write_tokens'] for r in rows),
                    'inherited': int(bool(own_time and first and first < own_time)), 'turn': turn})
            for call in cursor['calls']:
                result = cursor['results'].get(call['tool_use_id'], (None, None))
                self.insert('tool_calls', {**call, 'result_time': result[0], 'is_error': result[1]})
            self.turns(session_id, cursor['turns'], replies)
            main = [r for _, r in records if r.get('timestamp')]
            times = [ts(r['timestamp']) for r in main]
            own_times = [t for t in times if not own_time or t >= own_time]
            models = [r['model'] for r in replies.values() if r.get('model') and r['model'] != '<synthetic>']
            event = {}
            for item in self.ws_events.get(session_id, []):
                event.update({k: v for k, v in item.items() if v is not None})
            self.insert('sessions', {
                'session_id': session_id, 'name': event.get('name') or info.get('name'),
                'workspace': event.get('workspace') or info.get('workspace') or workspace,
                'metrics': str(metrics), 'project': path.parent.name, 'kind': info.get('kind'),
                'entrypoint': event.get('entrypoint') or info.get('entrypoint'),
                'goal': event.get('goal') or info.get('goal'), 'handoff': event.get('handoff') or info.get('handoff'),
                'handoff_version': event.get('handoff_version'), 'own_from_time': own_time,
                'own_from_line': own_line, 'first_time': min(times) if times else None,
                'last_time': max(times) if times else None, 'own_first_time': min(own_times) if own_times else None,
                'model': max(set(models), key=models.count) if models else None, 'version': cursor.get('version'),
                'cwd': cursor.get('cwd'), 'replies': len(replies), 'turns': len(cursor['turns']),
                'cost_usd_reported': cursor.get('cost'), 'transcript': str(path)})

    def turns(self, session_id, turns, replies):
        for index, turn in enumerate(turns):
            nxt = turns[index + 1]['start_time'] if index + 1 < len(turns) else None
            mine = [r for r in replies.values() if r['turn'] == turn['turn']]
            mine.sort(key=lambda r: r['time'] or '')
            end = max((r['end_time'] or r['time'] for r in mine), default=turn['start_time'])
            subs = self.db.execute('SELECT COUNT(*), COALESCE(SUM(input_tokens),0), COALESCE(SUM(output_tokens),0),'
                                   ' COALESCE(SUM(cache_read_tokens),0), COALESCE(SUM(cache_write_tokens),0)'
                                   ' FROM subagents WHERE session_id=? AND turn=?',
                                   (session_id, turn['turn'])).fetchone()
            calls = self.db.execute('SELECT COUNT(*) FROM tool_calls WHERE session_id=? AND turn=?',
                                    (session_id, turn['turn'])).fetchone()[0]
            cost = self.db.execute('SELECT SUM(cost_usd) FROM api_requests WHERE session_id=? AND time>=? AND '
                                   '(? IS NULL OR time<?)', (session_id, turn['start_time'], nxt, nxt)).fetchone()[0]
            # The plan's usage is the account's: the readings around a turn may come from any session.
            before = self.db.execute('SELECT five_hour, seven_day FROM usage_samples WHERE time<=? AND five_hour IS '
                                     'NOT NULL ORDER BY time DESC LIMIT 1', (turn['start_time'],)).fetchone()
            after = self.db.execute('SELECT five_hour, seven_day FROM usage_samples WHERE time>=? AND five_hour IS '
                                    'NOT NULL ORDER BY time LIMIT 1', (end,)).fetchone()
            self.insert('turns', {
                **turn, 'end_time': end, 'replies': len(mine), 'tool_calls': calls, 'subagents': subs[0],
                'input_tokens': sum(r['input_tokens'] for r in mine) + subs[1],
                'output_tokens': sum(r['output_tokens'] for r in mine) + subs[2],
                'cache_read_tokens': sum(r['cache_read_tokens'] for r in mine) + subs[3],
                'cache_write_tokens': sum(r['cache_write_tokens'] for r in mine) + subs[4], 'cost_usd': cost,
                'five_hour_before': before[0] if before else None, 'seven_day_before': before[1] if before else None,
                'five_hour_after': after[0] if after else None, 'seven_day_after': after[1] if after else None,
                'context_end': mine[-1]['context_tokens'] if mine else None})


def build(out=None, roots=None):
    """Build `derived/metrics.sqlite` of the instance from every metrics folder; returns its path and counts."""
    roots = [Path(r) for r in roots] if roots else common.all_metrics()
    out = Path(out) if out else common.instance_metrics() / 'derived' / 'metrics.sqlite'
    out.parent.mkdir(parents=True, exist_ok=True)
    # A temporary file of its own, renamed over `out` once whole: two builds at once each publish a whole database.
    fd, tmp = tempfile.mkstemp(dir=out.parent, prefix=f'.{out.name}.', suffix='.part')
    os.close(fd)
    tmp = Path(tmp)
    try:
        db = sqlite3.connect(tmp)
        try:
            db.executescript(SCHEMA)
            builder = Builder(db)
            for step in ('load_ws', 'load_statusline', 'load_hooks', 'load_otel', 'load_eval'):
                for metrics in roots:
                    getattr(builder, step)(metrics)
            builder.load_transcripts(roots)
            db.execute('INSERT INTO build_info VALUES (?, ?)', ('roots', json.dumps([str(r) for r in roots])))
            db.commit()
            counts = {t: db.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0]
                      for (t,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        finally:
            db.close()
        mask = os.umask(0)
        os.umask(mask)
        os.chmod(tmp, 0o666 & ~mask)  # as sqlite3 would create it; mkstemp makes it 0600
        tmp.replace(out)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return out, counts
