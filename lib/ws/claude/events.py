"""Events for claude-metrics: one JSON line per `ws claude` event in <workspace>/metrics/raw/ws/<UTC day>.jsonl, the
workspace the command acts on. One append, of one line; a failure to write never fails the command.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import time
from pathlib import Path

from .place import read_conf

# Events of a registry change, written once the registry is saved (registry.save): never for a change that failed.
QUEUED: list[tuple[str, Path, dict]] = []


def write(event: str, root: str | os.PathLike, **fields) -> None:
    """Appends one event to the events of `root`; fields that do not apply (None, empty) are left out."""
    try:
        root = Path(root)
        now = dt.datetime.fromtimestamp(time.time(), dt.timezone.utc)
        line = {'time': now.strftime('%Y-%m-%dT%H:%M:%SZ'), 'event': event,
                'workspace': read_conf(root).get('name') or root.name}
        line.update({key: value for key, value in fields.items() if value not in (None, '', [])})
        folder = root / 'metrics' / 'raw' / 'ws'
        folder.mkdir(parents=True, exist_ok=True)
        fd = os.open(folder / f'{now:%Y-%m-%d}.jsonl', os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
        try:
            os.write(fd, (json.dumps(line, ensure_ascii=False) + '\n').encode())
        finally:
            os.close(fd)
    except Exception:  # noqa: BLE001 - the metrics never stop a command
        pass


def queue(event: str, root: str | os.PathLike, **fields) -> None:
    QUEUED.append((event, Path(root), fields))


def flush() -> None:
    while QUEUED:
        event, root, fields = QUEUED.pop(0)
        write(event, root, **fields)
