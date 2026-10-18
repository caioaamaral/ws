"""One session's timeline: its prompts, replies, tool calls, subagents, compactions, `ws` events and plan usage,
in time order, read from `derived/metrics.sqlite`.

The file `build` writes (`<ws>/metrics/derived/sessions/<name>.jsonl`) holds no prompt, reply or tool output: a
prompt or a tool's result can hold a pasted token or a private file, and that folder may be tracked one day (no
repository tracks it today). It keeps short text the session wrote about its own work: each subagent's description,
and each tool call's target (a file's name for Read, Write and Edit). `claude-metrics timeline --text` joins the
prompts' and replies' text back from the raw transcript when it prints, on this machine only.
"""
import json
import os
import re
import shutil
import sqlite3
import tempfile
from collections import Counter
from pathlib import Path

from . import common


def find(db, key):
    """The session id for an id, an id's prefix or a `ws` name; the latest when a name was used twice."""
    row = db.execute('SELECT session_id FROM sessions WHERE session_id=? OR name=? ORDER BY last_time DESC LIMIT 1',
                     (key, key)).fetchone()
    if not row and len(key) >= 6:
        row = db.execute('SELECT session_id FROM sessions WHERE session_id LIKE ? LIMIT 1', (key + '%',)).fetchone()
    return row[0] if row else None


def events(db, session_id, own_only=True):
    own = 'AND inherited=0' if own_only else ''
    out = []
    for line, uuid, trigger, sender, start, turn in db.execute(
            f'SELECT line, uuid, trigger, sender, start_time, turn FROM turns WHERE session_id=? {own}',
            (session_id,)):
        out.append({'time': start, 'kind': 'prompt', 'trigger': trigger, 'from': sender, 'turn': turn, 'line': line,
                    'uuid': uuid})
    for row in db.execute(f'SELECT time, msg_id, line, turn, output_tokens, context_tokens, chars, model FROM '
                          f'messages WHERE session_id=? AND role="assistant" AND agent_id IS NULL {own}',
                          (session_id,)):
        out.append(dict(zip(('time', 'msg_id', 'line', 'turn', 'output_tokens', 'context_tokens', 'chars', 'model'),
                            row), kind='reply'))
    for row in db.execute(f'SELECT time, name, target, is_error, turn, agent_id FROM tool_calls WHERE session_id=? '
                          f'{own}', (session_id,)):
        event = dict(zip(('time', 'tool', 'target', 'is_error', 'turn', 'agent'), row), kind='tool')
        if event['tool'] in ('Read', 'Write', 'Edit') and event['target']:
            event['target'] = Path(event['target']).name
        out.append(event)
    for row in db.execute(f'SELECT first_time, last_time, agent_id, agent_type, description, replies, output_tokens, '
                          f'turn FROM subagents WHERE session_id=? {own}', (session_id,)):
        out.append({'time': row[0], 'kind': 'subagent_start', 'agent': row[2], 'type': row[3], 'description': row[4],
                    'turn': row[7]})
        out.append({'time': row[1], 'kind': 'subagent_end', 'agent': row[2], 'replies': row[5],
                    'output_tokens': row[6], 'turn': row[7]})
    for row in db.execute(f'SELECT time, trigger, pre_tokens, post_tokens FROM compactions WHERE session_id=? {own}',
                          (session_id,)):
        out.append(dict(zip(('time', 'trigger', 'pre_tokens', 'post_tokens'), row), kind='compaction'))
    for row in db.execute('SELECT time, event, name FROM ws_events WHERE session_id=?', (session_id,)):
        out.append({'time': row[0], 'kind': 'ws', 'event': row[1], 'name': row[2]})
    for row in db.execute('SELECT time, five_hour, seven_day, context_pct FROM usage_samples WHERE session_id=?',
                          (session_id,)):
        out.append(dict(zip(('time', 'five_hour', 'seven_day', 'context_pct'), row), kind='usage'))
    out.sort(key=lambda e: (e.get('time') or '', e['kind'] != 'prompt'))
    return out


def file_name(name, session_id, shared=False):
    """A named session's file name; a name that maps to the same file as another session's takes the session's id
    too (a name used twice, or `a/b:c` and `a-b-c`)."""
    if not name:
        return session_id
    base = re.sub(r'[/:]', '-', name)
    return f'{base}-{session_id[:8]}' if shared else base


def file_names(rows):
    """Each session's file name in one folder, `{session_id: name}` for `rows` of (session_id, name), no two the
    same: the sessions whose names map to one file take their id's start, and the full id if that is taken too."""
    bases = Counter(file_name(name, session_id) for session_id, name in rows)
    out, taken = {}, set()
    for session_id, name in rows:
        base = file_name(name, session_id)
        candidate = file_name(name, session_id, bases[base] > 1)
        if candidate in taken or (candidate != base and candidate in bases):
            candidate = f'{base}-{session_id}'
        out[session_id] = candidate
        taken.add(candidate)
    return out


def _swap_in(folder, files):
    """Write `folder` fresh with `files` ({name: text}) and swap it in, so no file of an earlier build stays."""
    folder.parent.mkdir(parents=True, exist_ok=True)
    new = Path(tempfile.mkdtemp(dir=folder.parent, prefix=f'.{folder.name}.new.'))
    try:
        mask = os.umask(0)
        os.umask(mask)
        os.chmod(new, 0o777 & ~mask)
        for name, text in files.items():
            (new / name).write_text(text)
        old = None
        if folder.exists():
            old = Path(tempfile.mkdtemp(dir=folder.parent, prefix=f'.{folder.name}.old.'))
            os.replace(folder, old)  # onto the empty folder mkdtemp made
        os.replace(new, folder)
    except BaseException:
        shutil.rmtree(new, ignore_errors=True)
        raise
    if old:
        shutil.rmtree(old, ignore_errors=True)


def write_all(db_path):
    """Write every named session's timeline into its workspace's `metrics/derived/sessions/`, the folder written
    fresh: a session renamed or gone leaves no file behind. Every metrics folder the build read is rewritten, even one
    left with no named session."""
    db = sqlite3.connect(db_path)
    rows = db.execute('SELECT session_id, name, metrics FROM sessions WHERE name IS NOT NULL '
                      'ORDER BY session_id').fetchall()
    roots = db.execute("SELECT value FROM build_info WHERE key='roots'").fetchone()
    by_folder = {str(Path(r) / 'derived' / 'sessions'): [] for r in (json.loads(roots[0]) if roots else [])}
    for session_id, name, metrics in rows:
        by_folder.setdefault(str(Path(metrics) / 'derived' / 'sessions'), []).append((session_id, name))
    written = 0
    for folder, sessions in by_folder.items():
        folder = Path(folder)
        if not sessions and not folder.exists():
            continue
        files = {}
        for session_id, name in file_names(sessions).items():
            files[f'{name}.jsonl'] = ''.join(json.dumps(e, separators=(',', ':')) + '\n'
                                             for e in events(db, session_id))
        _swap_in(folder, files)
        written += len(files)
    db.close()
    return written


def texts(transcript):
    """The text of each line of a transcript, by line number, for printing."""
    from .build import text_of
    out = {}
    for number, rec in common.read_jsonl(transcript):
        msg = rec.get('message') or {}
        text = text_of(msg.get('content'))
        if text.strip():
            key = msg.get('id') if rec.get('type') == 'assistant' and msg.get('id') else number
            out[key] = f'{out[key]} {text}' if key in out else text
    return out


def show(db_path, key, with_text=False, own_only=True, width=100):
    db = sqlite3.connect(db_path)
    session_id = find(db, key)
    if not session_id:
        print(f'claude-metrics: no session {key!r}')
        return 1
    name, transcript = db.execute('SELECT name, transcript FROM sessions WHERE session_id=?',
                                  (session_id,)).fetchone()
    print(f'# {name or session_id} ({session_id})')
    lines = texts(transcript) if with_text else {}
    for e in events(db, session_id, own_only):
        when = (e.get('time') or '')[:19].replace('T', ' ')
        kind = e['kind']
        if kind == 'prompt':
            what = f"prompt  turn {e['turn']} from {e['from']} ({e['trigger']})"
        elif kind == 'reply':
            what = f"reply   {e['output_tokens']} out, context {e['context_tokens']}"
        elif kind == 'tool':
            what = f"tool    {e['tool']}" + (f" {e['target']}" if e.get('target') else '') + \
                (' (error)' if e.get('is_error') else '') + (' [subagent]' if e.get('agent') else '')
        elif kind == 'subagent_start':
            what = f"agent > {e.get('type')}: {e.get('description')}"
        elif kind == 'subagent_end':
            what = f"agent < {e['replies']} replies, {e['output_tokens']} out"
        elif kind == 'compaction':
            what = f"compact {e['trigger']}: {e['pre_tokens']} -> {e['post_tokens']}"
        elif kind == 'ws':
            what = f"ws      {e['event']} {e.get('name') or ''}"
        else:
            what = f"usage   5h {e['five_hour']} · 7d {e['seven_day']} · ctx {e['context_pct']}"
        print(f'{when}  {what}')
        key = e.get('msg_id') if kind == 'reply' else e.get('line')
        if with_text and kind in ('prompt', 'reply') and key in lines:
            text = ' '.join(lines[key].split())
            print(f'                     {text[:width]}')
    db.close()
    return 0
