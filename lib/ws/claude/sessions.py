"""The sessions Claude Code keeps: transcripts (~/.claude/projects/<project>/<id>.jsonl), the running sessions'
files (~/.claude/sessions/<pid>.json), and what ws reads of them: names, kinds, states.
"""
from __future__ import annotations

import json
import os
import shutil
import time
from pathlib import Path

from .place import ClaudeError, Place
from .registry import is_done, load

ACTIVE_DAYS = 3


class Session:
    """One transcript; its header (name, first message, start folder) read on demand."""

    def __init__(self, path: Path, project_dir: Path | None = None):
        self.path = path
        self.id = path.stem
        self.project = path.parent
        stat = path.stat()
        self.mtime = stat.st_mtime
        self.size = stat.st_size
        self._scanned = False
        self.name = None
        self.first_uuid = None
        self.cwd = None
        self.started = None
        self.legacy = project_dir is not None and self.project != project_dir

    def scan_header(self) -> Session:
        if self._scanned:
            return self
        self._scanned = True
        with self.path.open(errors='ignore') as stream:
            for line in stream:
                if '"customTitle"' in line:
                    try:
                        self.name = json.loads(line).get('customTitle') or self.name
                    except json.JSONDecodeError:
                        pass
                    continue
                if self.first_uuid is None and '"uuid"' in line:
                    try:
                        record = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if record.get('type') in ('user', 'assistant'):
                        self.first_uuid = record.get('uuid')
                        self.cwd = record.get('cwd')
                        self.started = record.get('timestamp')
        return self

    def records(self):
        with self.path.open(errors='ignore') as stream:
            for line in stream:
                try:
                    yield json.loads(line)
                except json.JSONDecodeError:
                    continue


def process_start(pid) -> str | None:
    """Start time of a process in clock ticks (field 22 of /proc/<pid>/stat), or None where /proc is missing."""
    try:
        stat = Path(f'/proc/{pid}/stat').read_text()
    except OSError:
        return None
    # The command name (field 2) may hold spaces and parentheses: count the fields after its closing one.
    return stat.rsplit(')', 1)[1].split()[19]


def process_started_at(pid) -> float | None:
    """When a process started, in epoch seconds (boot time plus its start in clock ticks), or None."""
    try:
        boot = next(int(line.split()[1]) for line in Path('/proc/stat').read_text().splitlines()
                    if line.startswith('btime '))
        return boot + int(process_start(int(pid))) / os.sysconf('SC_CLK_TCK')
    except (OSError, ValueError, TypeError, StopIteration):
        return None


def parent_pid(pid) -> int | None:
    try:
        return int(Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()[1])
    except (OSError, ValueError, IndexError):
        return None


def running(place: Place) -> dict[str, dict]:
    """Sessions whose Claude Code process is alive, by session id. A file left by a session that crashed can name a
    pid the system gave since to another process: its `procStart` then differs from the process's start time."""
    found = {}
    for entry in (place.claude_home / 'sessions').glob('*.json'):
        try:
            info = json.loads(entry.read_text())
            pid = int(info['pid'])
            os.kill(pid, 0)
        except (OSError, ValueError, KeyError, json.JSONDecodeError):
            continue
        start = process_start(pid)
        if start and info.get('procStart') and start != str(info['procStart']):
            continue
        found[info.get('sessionId')] = info
    return found


def live_name(info: dict) -> str | None:
    """The name a running session was given by the user (`claude -n`, /rename), else None."""
    return info.get('name') if info.get('nameSource') == 'user' else None


def started_inside(place: Place, session: Session) -> bool:
    """True if the session was started in a subfolder of the root that belongs to no other (nested) workspace."""
    from ..workspace import is_workspace
    cwd = session.scan_header().cwd
    if not cwd:
        return False
    folder, root = Path(cwd), place.root
    if folder == root or not folder.is_relative_to(root):
        return False
    while folder != root:
        if is_workspace(folder):
            return False
        folder = folder.parent
    return True


def every(place: Place, include_legacy: bool = True) -> list[Session]:
    """The workspace's transcripts, newest first; with include_legacy, also those of sessions started in one of its
    folders, which Claude Code keeps in project folders named with this one's prefix."""
    sessions = [Session(path, place.project) for path in place.project.glob('*.jsonl')]
    if include_legacy:
        # The prefix alone is not enough: `-home-u-ws-robots-ue` (the workspace ~/ws/robots-ue) also starts with
        # `-home-u-ws-robots-`. Keep only sessions whose start folder really is inside this workspace, and not inside
        # another workspace nested in it.
        prefix = place.project.name + '-'
        for project in place.projects.glob(prefix + '*'):
            sessions += [s for s in (Session(path, place.project) for path in project.glob('*.jsonl'))
                         if started_inside(place, s)]
    return sorted(sessions, key=lambda session: session.mtime, reverse=True)


def unstarted_forks(place: Place, registry: dict) -> dict[str, dict]:
    """Forks recorded by `ws claude fork` whose session is not running and never wrote a transcript: Claude Code
    writes it at the first message, so a fork quit before one leaves only its registry entry. Returns {id: fork}."""
    live = running(place)
    return {sid: fork for sid, fork in registry['forks'].items()
            if sid not in live and not (place.project / f'{sid}.jsonl').exists()}


def find(place: Place, key: str, sessions: list[Session] | None = None) -> Session:
    """The session a name, id or id prefix names (an entrypoint's name gives its session); ClaudeError when none
    or several do."""
    registry = load(place.registry_file)
    if key in registry['entrypoints']:
        key = registry['entrypoints'][key]['id']
    sessions = sessions or every(place)
    matches = [s for s in sessions if s.id == key]
    matches = matches or [s for s in sessions if s.id.startswith(key)]
    matches = matches or [s for s in sessions if s.scan_header().name == key]
    if not matches:
        if any(fork.get('name') == key for fork in unstarted_forks(place, registry).values()):
            raise ClaudeError(f'ws claude: the fork {key} was quit before its first message, so it has no transcript; '
                              f'fork it again (ws claude fork drops the old entry), or drop it with: ws claude rm {key}')
        raise ClaudeError(f'ws claude: no session matches {key!r}')
    if len(matches) > 1:
        listed = ', '.join(f'{s.id[:8]} ({s.scan_header().name or "no name"})' for s in matches)
        raise ClaudeError(f'ws claude: {key!r} matches several sessions: {listed}')
    return matches[0].scan_header()


def classify(session: Session, registry: dict, entry_by_id: dict, entry_by_uuid: dict) -> tuple[str, str | None]:
    """(kind, parent entrypoint name or None): legacy, entrypoint, fork (its parent inferred from its first message
    when the registry does not know it), or session."""
    if session.legacy:
        return 'legacy', None
    if session.id in entry_by_id:
        return 'entrypoint', None
    fork = registry['forks'].get(session.id)
    if fork:
        return 'fork', fork.get('entrypoint')
    parent = entry_by_uuid.get(session.scan_header().first_uuid)
    if parent:
        return 'fork', parent + ' (inferred)'
    return 'session', None


def state_of(session: Session, live: dict, fork: dict | None = None) -> str:
    info = live.get(session.id)
    if is_done(fork):
        return f"done {fork.get('done', '?')}" + (f", running (pid {info['pid']})" if info else '')
    if info:
        return f"running ({info.get('status', 'live')}, pid {info['pid']})"
    if time.time() - session.mtime < ACTIVE_DAYS * 86400:
        return 'active'
    return 'stale'


def delete(session: Session) -> None:
    session.path.unlink()
    companion = session.path.with_suffix('')
    if companion.is_dir():
        shutil.rmtree(companion)


def user_texts(path: Path):
    """The texts the user typed in a transcript, without the meta records and the commands (`<command-name>`...)."""
    for record in Session(path).records():
        if record.get('type') != 'user' or record.get('isMeta'):
            continue
        content = record.get('message', {}).get('content')
        if isinstance(content, list):
            content = ' '.join(block.get('text', '') for block in content
                               if isinstance(block, dict) and block.get('type') == 'text')
        if isinstance(content, str) and content.strip() and not content.lstrip().startswith('<'):
            yield content


def first_request(place: Place, session_id: str, registry: dict) -> str | None:
    """What the user first asked a fork, past the conversation copied from its entrypoint."""
    fork = registry['forks'].get(session_id)
    entry = registry['entrypoints'].get((fork or {}).get('entrypoint'))
    path = place.project / f'{session_id}.jsonl'
    if not path.exists():
        return None
    skip = 0
    if entry and (place.project / f'{entry["id"]}.jsonl').exists():
        skip = sum(1 for _ in user_texts(place.project / f'{entry["id"]}.jsonl'))
    for index, text in enumerate(user_texts(path)):
        if index >= skip:
            text = ' '.join(text.split())
            return text[:200] + ('...' if len(text) > 200 else '')
    return None
