"""The registry of a workspace's sessions, <root>/.claude/sessions.json: `entrypoints` by name ({id, scope, created,
tag, refresh_requests}) and `forks` by session id ({name, entrypoint, created, goal, paths, handoff, prompt, status,
done, task, subtask}: `task` and `subtask` only for a fork started with `fork --task`, `subtask` empty for the
task's lead). Written in place, never by a rename, since its lock is taken on the file itself.
"""
from __future__ import annotations

import contextlib
import fcntl
import json
import os
from pathlib import Path

from . import events


def load(path: str | os.PathLike) -> dict:
    path = Path(path)
    text = path.read_text() if path.exists() else ''
    # Empty only for the moment between lock() creating it and its first save.
    return json.loads(text) if text.strip() else {'entrypoints': {}, 'forks': {}}


def save(registry: dict, path: str | os.PathLike) -> None:
    """Writes the registry, then the events queued for the change it saves."""
    Path(path).write_text(json.dumps(registry, indent=2, sort_keys=True) + '\n')
    events.flush()


LOCKS: dict[Path, list] = {}


@contextlib.contextmanager
def lock(path: str | os.PathLike):
    """Serializes the load-change-save of a registry across processes (every running session's prompt hook syncs
    the names at once), and is reentrant within one. The lock is on the registry file itself, opened for reading,
    so it adds no file to the workspace and works where the file cannot be written."""
    path = Path(path)
    held = LOCKS.get(path)
    if held:
        held[1] += 1
    else:
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        stream = path.open('r')
        fcntl.flock(stream, fcntl.LOCK_EX)
        held = LOCKS[path] = [stream, 1]
    try:
        yield
    finally:
        held[1] -= 1
        if not held[1]:
            del LOCKS[path]
            held[0].close()


def entry_ids(registry: dict) -> set[str]:
    return {e['id'] for e in registry['entrypoints'].values()}


def is_done(fork: dict | None) -> bool:
    return (fork or {}).get('status') == 'done'
