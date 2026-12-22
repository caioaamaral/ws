"""The waits: a task fork waiting on the user in its own session, as the hook plugins/ws/hooks/task-wait.py records
them in $XDG_STATE_HOME/ws/waits/<session id>.json (one per session), and what `ws task` shows of them.

A wait is listed when it is shown (a permission dialog only once its Notification came), its task is one of those
listed, and nothing is left to answer: not when the fork's subtask is `done` or `parked`, nor a lead's (no subtask)
once the task is `done`. A wait whose session is not running is `ended`: a `permission` one is dropped then, since
the dialog died with the process.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from . import store
from .store import Task
from ..claude.place import Place

KINDS = ('permission', 'denied', 'question')
HIDDEN = ('tool', 'shown', 'below')


def folder(place: Place) -> Path:
    return place.context.state / 'waits'


def files(place: Place) -> list[tuple[Path, dict]]:
    """(path, wait) of every wait file that reads, oldest first."""
    out = []
    where = folder(place)
    for path in where.glob('*.json') if where.is_dir() else []:
        try:
            wait = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(wait, dict) and wait.get('kind') in KINDS and wait.get('task'):
            out.append((path, wait))
    return sorted(out, key=lambda entry: (entry[1].get('since') or '', entry[0].name))


def same_root(written: object, root: Path) -> bool:
    """Whether a wait's `workspace_root` names the workspace at `root`, links and trailing slashes resolved."""
    return isinstance(written, str) and bool(written) and os.path.realpath(written) == os.path.realpath(root)


def running(place: Place) -> set:
    from ..claude import sessions
    try:
        return set(sessions.running(place))
    except OSError:
        return set()


def of_task(task: Task, found: list[tuple[Path, dict]], live: set) -> list[dict]:
    """The waits of one task to show, oldest first."""
    fields = store.read(task.file)[0]
    states = {}
    for item_id in task.ids('s'):
        try:
            states[item_id] = store.read(task.path(item_id))[0].get('status')
        except Exception:
            continue
    out = []
    for _, wait in found:
        if wait['task'] != task.id or not same_root(wait.get('workspace_root'), task.place.root) or not wait.get('shown'):
            continue
        subtask = wait.get('subtask') or None
        if subtask and states.get(subtask) in ('done', 'parked'):
            continue
        if not subtask and fields.get('status') == 'done':
            continue
        ended = bool(wait.get('ended')) or wait.get('session_id') not in live
        if ended and wait['kind'] == 'permission':
            continue
        shown = {k: v for k, v in wait.items() if k not in HIDDEN}
        shown.update(subtask=subtask, role='worker' if subtask else 'lead', ended=ended)
        out.append(shown)
    return out


def of_tasks(tasks: list[Task]) -> list[dict]:
    """The waits of every task given, oldest first."""
    if not tasks:
        return []
    place = tasks[0].place
    found, live = files(place), running(place)
    out = [wait for task in tasks for wait in of_task(task, found, live)]
    return sorted(out, key=lambda wait: wait.get('since') or '')


def clear(task: Task, session: str) -> tuple[str, dict | None]:
    """Remove the wait of the session named (or its id) on the task: (the line to print, the wait removed)."""
    for path, wait in files(task.place):
        if wait['task'] == task.id and same_root(wait.get('workspace_root'), task.place.root) \
                and session in (wait.get('session'), wait.get('session_id')):
            try:
                path.unlink()
            except FileNotFoundError:
                break
            shown = {k: v for k, v in wait.items() if k not in HIDDEN}
            return f"cleared the {wait['kind']} wait of {wait.get('session') or wait.get('session_id')}: " \
                   f"{wait.get('what') or ''}", shown
    return f'no wait of {session} on {task.id}', None


# ----- the text forms -------------------------------------------------------------------------------------------------

def since_text(since: str | None) -> str:
    """`HH:MM` (UTC, as the files keep it), with the date when it is not today."""
    import time
    if not since or len(since) < 16:
        return '?'
    today = time.strftime('%Y-%m-%d', time.gmtime())
    return since[11:16] if since[:10] == today else f'{since[5:10]} {since[11:16]}'


def line(wait: dict, with_task: bool = True) -> str:
    where = f"{wait['task']}  " if with_task else ''
    ended = ' (ended, resume to answer)' if wait.get('ended') else ''
    return (f"{where}{wait.get('subtask') or 'lead'}  {wait.get('session') or wait.get('session_id')}  "
            f"{wait['kind']} since {since_text(wait.get('since'))}{ended}: {wait.get('what') or ''}")
