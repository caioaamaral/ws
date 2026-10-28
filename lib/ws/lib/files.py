"""Files written whole or under a lock: what two programs may write at the same moment."""
from __future__ import annotations

import fcntl
import hashlib
import os
from pathlib import Path


def atomic_write(path: str | os.PathLike, text: str) -> None:
    """Writes a file through a temporary one beside it, so a reader sees the old text or the new, never half."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f'.{path.name}.tmp-{os.getpid()}')
    temporary.write_text(text)
    os.replace(temporary, path)


class FileLock:
    """A lock beside a file (`.<stem>.lock`), held while its state is read, checked and written again."""

    def __init__(self, path: str | os.PathLike):
        self.path = lock_path(path)

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.stream = self.path.open('w')
        fcntl.flock(self.stream, fcntl.LOCK_EX)
        return self

    def __exit__(self, *exc):
        self.stream.close()


def lock_path(path: str | os.PathLike) -> Path:
    return Path(path).with_name(f'.{Path(path).stem}.lock')


def blob_hash(path: str | os.PathLike) -> str | None:
    """git's blob hash of a file (`git hash-object`), also for one git does not track; None when it does not read."""
    try:
        data = Path(path).read_bytes()
    except OSError:
        return None
    return hashlib.sha1(b'blob %d\0' % len(data) + data).hexdigest()


def line_count(path: str | os.PathLike) -> int | None:
    """The lines of a file, or None when it does not read."""
    try:
        with open(path, 'rb') as f:
            return sum(1 for _ in f)
    except OSError:
        return None
