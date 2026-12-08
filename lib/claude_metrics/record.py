"""The recorder Claude Code calls: the hook command.

It reads the JSON Claude Code passes on stdin, appends a line to the session's workspace, and never fails the
session: an error is swallowed, so a full disk loses a line, not a reply.

The plan's usage comes from the status line's input, the only place Claude Code gives it. The status line is not
this tool's: any status line command that saves its input as `$XDG_RUNTIME_DIR/claude-statusline/<session>.json`
lets each hook read the latest one and record it, dated by the file's time. The status line
refreshes after the `Stop` hook, so a turn's last reading is recorded by the next event (the next prompt, or the
session's end).
"""
import fcntl
import hashlib
import json
import os
import sys
from pathlib import Path

from datetime import datetime, timezone

from . import common

# The fields of a hook's input kept as they are: ids, paths and the short values Claude Code picks from a list. Every
# other field is reduced to its length (`<field>_chars`; a list or an object, the length of its JSON): the prompt,
# the replies, the tools' input and output, the instructions after `/compact`, the compaction's summary, an error's
# details, a notification's message, and any field a later Claude Code adds. Numbers and booleans are kept.
HOOK_KEEP = frozenset((
    'transcript_path', 'cwd', 'permission_mode', 'source', 'model', 'reason', 'trigger', 'stop_hook_active',
    'agent_id', 'agent_type', 'agent_transcript_path', 'tool_name', 'tool_use_id', 'notification_type', 'error',
))


def status_cache(session):
    base = os.environ.get('XDG_RUNTIME_DIR') or '/tmp'
    return Path(base) / 'claude-statusline' / f'{session}.json'


def _digest(data):
    """The hash of the readings that matter: the model, the plan's usage, the context and the cost."""
    key = {
        'model': (data.get('model') or {}).get('id'),
        'rate_limits': data.get('rate_limits'),
        'context': {k: (data.get('context_window') or {}).get(k)
                    for k in ('total_input_tokens', 'total_output_tokens', 'used_percentage', 'context_window_size')},
        'cost': (data.get('cost') or {}).get('total_cost_usd'),
    }
    return hashlib.sha1(json.dumps(key, sort_keys=True).encode()).hexdigest()


def record_status(session, metrics):
    """Append the status line's latest input for this session when its readings changed, at the time it was saved.

    The state file holds the digest of the last reading recorded; it is locked from the check to the mark, so two
    hooks of one session at once record a reading once. The mark is written after the append: a failed append is
    tried again at the next event."""
    cache = status_cache(session)
    try:
        data = json.loads(cache.read_text())
        saved = cache.stat().st_mtime
    except (OSError, ValueError):
        return False
    if not isinstance(data, dict):
        return False
    digest = _digest(data)
    fd = os.open(common.state_dir() / f'statusline-{session}', os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        if os.read(fd, 64).decode(errors='replace') == digest:
            return False
        time = datetime.fromtimestamp(saved, timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%f')[:23] + 'Z'
        common.append(metrics, 'statusline', {'time': time, **data})
        os.ftruncate(fd, 0)
        os.pwrite(fd, digest.encode(), 0)
        return True
    finally:
        os.close(fd)  # closing releases the lock


def copy_detached(transcript, metrics):
    """Copy the session's transcript in a process of its own, in a session of its own and with /dev/null for its
    standard files, so it holds none of the hook's pipes: the hook returns at once, and the copy goes on after it,
    whatever the transcript's size."""
    code = ('import sys; sys.path.insert(0, sys.argv[1]); from claude_metrics import copy; '
            'copy.copy_transcript(sys.argv[2], sys.argv[3])')
    devnull = [(os.POSIX_SPAWN_OPEN, fd, os.devnull, os.O_RDWR, 0) for fd in (0, 1, 2)]
    os.posix_spawn(sys.executable, [sys.executable, '-I', '-c', code, str(Path(__file__).resolve().parent.parent),
                                    str(transcript), str(metrics)], os.environ, file_actions=devnull, setsid=True)


def reduce(data, environ=None):
    """The hook's record of an input: the kept fields as they are, every other one by its length. A session started
    on a task (`ws claude fork --task`, which sets WS_TASK and WS_SUBTASK) adds `task` and `subtask` (empty for the
    task's lead) to each of its events."""
    environ = os.environ if environ is None else environ
    record = {'time': common.now(), 'event': data.get('hook_event_name'), 'session': data.get('session_id')}
    if environ.get('WS_TASK'):
        record['task'] = environ['WS_TASK']
        record['subtask'] = environ.get('WS_SUBTASK') or ''
    for key, value in data.items():
        if key in ('hook_event_name', 'session_id'):
            continue
        if key in HOOK_KEEP or value is None or isinstance(value, (bool, int, float)):
            record[key] = value
        elif isinstance(value, str):
            record[f'{key}_chars'] = len(value)
        else:
            record[f'{key}_chars'] = len(json.dumps(value, ensure_ascii=False))
    return record


def hook(stdin=None):
    raw = (stdin or sys.stdin).read()
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return 0
    try:
        record = reduce(data)
        workspace = common.workspace_from_env()
    except Exception as error:
        print(f'claude-metrics hook: {error}', file=sys.stderr)
        return 0
    if record['session'] and record['event'] == 'SessionStart':
        # first and on its own, so a record that fails to be written keeps no event from the receiver; once per
        # start or resume: a config change waits for a restart
        try:
            common.mark_session(record['session'], common.telemetry_on(workspace))
        except Exception as error:
            print(f'claude-metrics hook: {error}', file=sys.stderr)
    try:
        metrics = common.metrics_of(workspace)
        common.append(metrics, 'hooks', record)
        if record['session']:
            record_status(record['session'], metrics)
        if record['event'] in ('SessionEnd', 'PreCompact') and data.get('transcript_path'):
            copy_detached(data['transcript_path'], metrics)
    except Exception as error:
        print(f'claude-metrics hook: {error}', file=sys.stderr)
    return 0
