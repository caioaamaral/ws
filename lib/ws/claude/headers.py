"""The transcripts' headers (name, first uuid, start folder, start time) kept between runs, in
$XDG_CACHE_HOME/ws/headers.json (~/.cache/ws): `ws claude list` reads hundreds of transcripts, some of hundreds of
megabytes, and a header changes only when its transcript does.

An entry is keyed by the transcript's path and valid for its mtime and size. A transcript that only grew (Claude Code
appends to it) is read from where the entry stopped, so a rename (a new `customTitle` record) is seen without reading
the transcript again; any other change reads it whole. The file is written once per run, at exit and atomically; a
missing or broken file is an empty cache, and a cache that cannot be written is left as it was.
"""
from __future__ import annotations

import atexit
import json
import os
import tempfile
from pathlib import Path

from ..context import Context

VERSION = 1
FIELDS = ('name', 'first_uuid', 'cwd', 'started')


class Cache:
    """The entries of one cache file, for the transcripts under `projects` (others are never cached)."""

    def __init__(self, file: Path, projects: Path):
        self.file = file
        self.projects = projects
        self._entries: dict | None = None
        self._changed: dict[str, dict] = {}
        self._registered = False

    def covers(self, path: Path) -> bool:
        return path.is_relative_to(self.projects)

    @property
    def entries(self) -> dict:
        if self._entries is None:
            self._entries = read(self.file)
        return self._entries

    def get(self, path: Path) -> dict | None:
        return self.entries.get(str(path))

    def put(self, path: Path, entry: dict) -> None:
        self.entries[str(path)] = entry
        self._changed[str(path)] = entry
        if not self._registered:
            self._registered = True
            atexit.register(self.save)

    def save(self) -> None:
        """Merge this run's entries into the file as it is now (another run may have written it meanwhile), drop the
        entries of transcripts that are gone, and replace the file in one rename."""
        if not self._changed:
            return
        entries = read(self.file)
        entries.update(self._changed)
        entries = {key: entry for key, entry in entries.items() if os.path.exists(key)}
        try:
            self.file.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=self.file.parent, prefix='.headers.', suffix='.tmp')
            try:
                with os.fdopen(fd, 'w', encoding='utf-8') as stream:
                    json.dump({'version': VERSION, 'entries': entries}, stream, separators=(',', ':'))
                os.replace(tmp, self.file)
            except BaseException:
                os.unlink(tmp)
                raise
        except OSError:
            return
        self._changed.clear()


def read(file: Path) -> dict:
    try:
        data = json.loads(file.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict) or data.get('version') != VERSION or not isinstance(data.get('entries'), dict):
        return {}
    return {key: entry for key, entry in data['entries'].items() if isinstance(entry, dict)}


_cache: Cache | None = None


def cache() -> Cache:
    """This run's cache: the folder and the transcripts' home of the environment ws runs in."""
    global _cache
    if _cache is None:
        context = Context.from_environ()
        folder = Path(context.environ.get('XDG_CACHE_HOME') or context.user_home / '.cache') / 'ws'
        _cache = Cache(folder / 'headers.json', context.user_home / '.claude' / 'projects')
    return _cache


def use(new: Cache | None) -> None:
    """Replace this run's cache (None: the environment's again, found on next use); for the specs."""
    global _cache
    _cache = new


def scan(path: Path, mtime_ns: int, size: int) -> dict:
    """The header of the transcript at `path`, whose stat gave `mtime_ns` and `size`: from the cache when it matches,
    else read (from the entry's end when the transcript only grew) and recorded."""
    store = cache()
    if not store.covers(path):
        return read_header(path, {}, 0)
    entry = store.get(path)
    if entry is not None and entry.get('mtime_ns') == mtime_ns and entry.get('size') == size:
        return entry
    grown = (entry is not None and isinstance(entry.get('offset'), int) and isinstance(entry.get('size'), int)
             and 0 < entry['offset'] <= entry['size'] < size)
    header = read_header(path, entry if grown else {}, entry['offset'] if grown else 0)
    store.put(path, dict(header, mtime_ns=mtime_ns, size=size))
    return header


def read_header(path: Path, start: dict, offset: int) -> dict:
    """Read the header from `offset` on, continuing the fields of `start`; `offset` in the result is the end of the
    last whole line, where a later read can go on."""
    header = {field: start.get(field) for field in FIELDS}
    with path.open('rb') as stream:
        stream.seek(offset)
        for raw in stream:
            if raw.endswith(b'\n'):
                offset += len(raw)
            line = raw.decode(errors='ignore')
            if '"customTitle"' in line:
                try:
                    header['name'] = json.loads(line).get('customTitle') or header['name']
                except json.JSONDecodeError:
                    pass
                continue
            if header['first_uuid'] is None and '"uuid"' in line:
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if record.get('type') in ('user', 'assistant'):
                    header['first_uuid'] = record.get('uuid')
                    header['cwd'] = record.get('cwd')
                    header['started'] = record.get('timestamp')
    header['offset'] = offset
    return header
