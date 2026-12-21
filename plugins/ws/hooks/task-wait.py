#!/usr/bin/env python3
"""Waits hook: records that a task fork waits on the user in its own session, so `ws task inbox list` and the
window's Tasks view show it (the contract session-waits of ws/task-layer-gaps; doc/claude-code.md, "Waits").

Three kinds of wait, one file per session, $XDG_STATE_HOME/ws/waits/<session id>.json, written whole:

  - `permission`: a permission dialog. `PermissionRequest` writes it hidden (`shown: false`); the `Notification` of
    type `permission_prompt`, about 6 s later, shows it. Cleared by the next `PostToolUse`, `PostToolUseFailure`,
    `Stop`, `Interrupt` or `UserPromptSubmit`, and by `SessionEnd`.
  - `denied`: auto mode refused a call (`PermissionDenied`). Cleared only by a `PostToolUse` of the same tool with the
    same input (the user approved it and the fork retried it), or by `ws task wait clear`; `SessionEnd` marks it
    `ended`.
  - `question`: the turn ended on a question (`Stop`; the rule is shared/reply.py's, the stop hook's). Cleared by the
    next `UserPromptSubmit`, `PreToolUse` or `PostToolUse`, or a `Stop` whose reply asks nothing; `SessionEnd` marks
    it `ended`.

A newer wait replaces the older one, except a `denied` wait: a wait written over it keeps it under `below`, and it
comes back once that wait is cleared, since nothing but the retried call or the user ends a refusal. `SessionStart`
with source `resume` sets `ended` back to false.

Only task forks (`WS_TASK` set): elsewhere it exits before reading its input. It never decides anything: it prints
nothing and exits 0, whatever happens. WS_TASK_WAIT=off turns it off.
"""
import os
import sys


def wait_file(environ, session_id):
    import re
    from pathlib import Path
    state_home = Path(environ.get('XDG_STATE_HOME') or Path.home() / '.local' / 'state')
    return state_home / 'ws' / 'waits' / (re.sub(r'[^A-Za-z0-9._-]', '_', session_id) + '.json')


def load(path):
    import json
    try:
        found = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    return found if isinstance(found, dict) and found.get('kind') else None


def save(path, wait):
    import json
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f'.{path.name}.{os.getpid()}.tmp')
    temporary.write_text(json.dumps(wait, ensure_ascii=False))
    os.replace(temporary, path)


def drop(path, wait):
    """Clear the top wait: the `denied` one under it comes back, else the file goes."""
    below = wait.get('below')
    if isinstance(below, dict) and below.get('kind'):
        save(path, below)
        return below
    try:
        path.unlink()
    except FileNotFoundError:
        pass
    return None


def input_sha(tool_input):
    import hashlib
    import json
    return hashlib.sha256(json.dumps(tool_input, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


def one_line(text, limit=200):
    text = ' '.join(str(text).split())
    return text if len(text) <= limit else text[:limit - 1] + '…'


def describe(tool, tool_input):
    """`<tool>: <what it does>`: the command, the file, the address, else the input as JSON."""
    import json
    if isinstance(tool_input, dict):
        for key in ('command', 'file_path', 'notebook_path', 'url', 'pattern', 'path', 'description', 'prompt'):
            if isinstance(tool_input.get(key), str) and tool_input[key].strip():
                return f'{tool}: {tool_input[key]}'
        if tool_input:
            return f'{tool}: {json.dumps(tool_input, ensure_ascii=False)}'
    return str(tool)


def registry_name(root, session_id):
    import json
    try:
        forks = json.loads((root / '.claude' / 'sessions.json').read_text()).get('forks') or {}
    except (OSError, ValueError, AttributeError):
        return None
    fork = forks.get(session_id)
    return fork.get('name') if isinstance(fork, dict) else None


def workspace_name(root):
    import subprocess
    try:
        done = subprocess.run(['git', 'config', '-f', str(root / '.ws' / 'config'), 'workspace.name'],
                              capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return root.name
    return done.stdout.strip() or root.name


def new_wait(event, environ, kind, what, tool=None, shown=True):
    import time
    from pathlib import Path
    session_id = event.get('session_id') or ''
    # Resolved, as the readers compare it: a linked path or a trailing slash names the same workspace.
    root = Path(os.path.realpath(environ.get('CLAUDE_PROJECT_DIR') or event.get('cwd') or '.'))
    return {'session_id': session_id, 'session': registry_name(root, session_id), 'workspace': workspace_name(root),
            'workspace_root': str(root), 'task': environ.get('WS_TASK') or '',
            'subtask': environ.get('WS_SUBTASK') or None, 'kind': kind, 'what': one_line(what), 'tool': tool,
            'shown': shown, 'ended': False, 'since': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}


def put(path, wait, old):
    """Write a new wait over the old one, keeping a `denied` one under it."""
    if old:
        below = old if old.get('kind') == 'denied' else old.get('below')
        if isinstance(below, dict) and below.get('kind') == 'denied':
            wait['below'] = {k: v for k, v in below.items() if k != 'below'}
    save(path, wait)


def matches(wait, event):
    tool = wait.get('tool') or {}
    return (wait.get('kind') == 'denied' and tool.get('name') == event.get('tool_name')
            and tool.get('input_sha') == input_sha(event.get('tool_input')))


def handle(event, environ, path):
    name = event.get('hook_event_name') or ''
    if name in ('PreToolUse', 'PostToolUse') and not path.exists():
        return   # the common case: a working fork, nothing to clear
    wait = load(path)
    kind = wait.get('kind') if wait else None

    if name == 'PermissionRequest':
        tool, tool_input = event.get('tool_name') or '?', event.get('tool_input')
        put(path, new_wait(event, environ, 'permission', describe(tool, tool_input),
                           {'name': tool, 'input_sha': input_sha(tool_input)}, shown=False), wait)
    elif name == 'Notification':
        if event.get('notification_type') == 'permission_prompt' and kind == 'permission' and not wait.get('shown'):
            wait['shown'] = True
            save(path, wait)
    elif name == 'PermissionDenied':
        tool, tool_input = event.get('tool_name') or '?', event.get('tool_input')
        reason = one_line(event.get('reason') or '', 80)
        what = describe(tool, tool_input)
        if reason:
            what = f'{one_line(what, 190 - len(reason))} (auto mode: {reason})'
        put(path, new_wait(event, environ, 'denied', what, {'name': tool, 'input_sha': input_sha(tool_input)}), wait)
    elif name == 'PreToolUse':
        if kind == 'question':
            drop(path, wait)
    elif name == 'PostToolUse':
        while wait and (wait.get('kind') in ('permission', 'question') or matches(wait, event)):
            wait = drop(path, wait)
    elif name in ('PostToolUseFailure', 'Interrupt'):
        if kind == 'permission':
            drop(path, wait)
    elif name == 'UserPromptSubmit':
        if kind in ('permission', 'question'):
            drop(path, wait)
    elif name == 'Stop':
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'shared'))
        from reply import ends_on_question, last_prose_line, last_reply
        if kind == 'permission':
            wait = drop(path, wait)
            kind = wait.get('kind') if wait else None
        text = last_reply(event)
        if ends_on_question(text):
            put(path, new_wait(event, environ, 'question', last_prose_line(text)), wait)
        elif kind == 'question':
            drop(path, wait)
    elif name == 'SessionStart':
        if wait and event.get('source') == 'resume' and wait.get('ended'):
            wait['ended'] = False
            save(path, wait)
    elif name == 'SessionEnd':
        if kind == 'permission':
            wait = drop(path, wait)
        if wait:
            wait['ended'] = True
            save(path, wait)


def main():
    if not os.environ.get('WS_TASK') or os.environ.get('WS_TASK_WAIT') == 'off':
        return 0
    import json
    try:
        event = json.load(sys.stdin)
        if isinstance(event, dict) and event.get('session_id'):
            handle(event, os.environ, wait_file(os.environ, event['session_id']))
    except Exception:   # a hook that fails never gets in a session's way
        pass
    return 0


if __name__ == '__main__':
    sys.exit(main())
