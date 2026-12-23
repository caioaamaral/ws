"""Where a workspace's tasks are, and how their files are read, numbered and written.

The task folder comes from the role `task` (`role.task.path` of the instance's or the workspace's .ws/config), with
`tasks/<package>/<name>/` when no role says. A task is named `<package>/<name>`, or `<name>` alone when it is the only
one of that name in the workspace.

`task.md`, the subtasks and the inbox items are trackable files, `<name>.trailer.md`: `mdtrack init` makes each one
(`track`), and their trailer, where MdNotes keeps the notes, is written by mdtrack, mdnotes and mdtrailer only. `read`
leaves it out and `write` puts it back as it is on disk, under the trailer lock those tools take too
(`trailer_locked`). A file named `<name>.md` (a task written before, or made
without mdtrack installed) is read and written the same way, and stays plain.

A command's writes run in a block of the task folder's lock (`locked`), which keeps what the block did: when it ends,
each trackable file whose document it changed gets one mdtrack round, `ws task <command>` (`running` names it), the
files of one block sharing a round id; when it fails, the files it made are removed, so a command leaves its new files
whole or not at all.
"""
from __future__ import annotations

import contextlib
import contextvars
import errno
import fcntl
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from . import TaskError
from ..claude.place import Place
from ..lib import frontmatter

DEFAULT_PATH = 'tasks/<package>/<name>/'
GATES = {'G0': 'spec', 'G1': 'decomposition', 'G2': 'contracts', 'G3': 'integration'}
TASK_STATES = ('spec', 'active', 'merging', 'done', 'closed')
GATE_STATES = ('pending', 'open', 'approved', 'changes')
SUBTASK_STATES = ('proposed', 'active', 'done', 'parked')
ITEM_TYPES = ('gate', 'contract', 'subtask-proposal', 'decision-batch', 'criterion', 'approval')
ITEM_STATES = ('open', 'approved', 'changes', 'parked')
PR_STATES = ('open', 'merged', 'closed')
DECISION_STATES = ('taken', 'vetoed')
VERDICTS = ('pass', 'changes', 'escalate')
SEVERITIES = ('high', 'medium', 'low')

TASK_FIELDS = ('kind', 'name', 'package', 'goal', 'lead', 'status', 'acceptance', 'gates', 'created', 'done',
               'closed', 'reason')
SUBTASK_FIELDS = ('kind', 'id', 'title', 'parent', 'fork', 'paths', 'test', 'status', 'why', 'proposed_by', 'item',
                  'created', 'answered', 'note', 'prs', 'done')
ITEM_FIELDS = ('kind', 'id', 'task', 'type', 'gate', 'title', 'from', 'blocks', 'refs', 'evidence', 'range', 'fork',
               'commands', 'status',
               'note', 'comments', 'created', 'answered', 'answered_by', 'vetoed', 'supersedes', 'superseded_by')
DECISION_FIELDS = ('id', 'title', 'subtask', 'status', 'by', 'created', 'vetoed')
REVIEW_FIELDS = ('kind', 'id', 'item', 'subtask', 'range', 'verdict', 'criteria', 'findings', 'by', 'created')

# The folder and file prefix of each numbered item.
FOLDERS = {'s': 'subtasks', 'd': 'decisions', 'i': 'inbox', 'r': 'reviews'}
NAME = re.compile(r'[a-z0-9][a-z0-9._-]*\Z')
SUFFIX = '.trailer.md'
TRAILER = re.compile(r'^<!-- trailer v1\r?$', re.M)   # the marker line, exactly (mdtrailer's format)
TRAILER_END = re.compile(r'(?:\A|\n)-->\r?\n?\Z')   # the file's last line, exactly
TRIES = 5   # how often `write` starts again when another tool changed the file while it wrote


def named(folder: Path, stem: str) -> Path:
    """The file `<stem>.trailer.md` of a folder, else `<stem>.md` (also when neither exists)."""
    trackable = folder / f'{stem}{SUFFIX}'
    return trackable if trackable.is_file() else folder / f'{stem}.md'


def task_file(folder: Path) -> Path | None:
    """A task folder's task.trailer.md or task.md, None when it has neither."""
    found = named(folder, 'task')
    return found if found.is_file() else None


class Task:
    """One task: its workspace (a Place), package, name and folder."""

    def __init__(self, place: Place, package: str, name: str, folder: Path):
        self.place, self.package, self.name, self.folder = place, package, name, folder

    @property
    def id(self) -> str:
        return f'{self.package}/{self.name}'

    @property
    def file(self) -> Path:
        return named(self.folder, 'task')

    def path(self, item_id: str) -> Path:
        """The file of s<N>, d<N>, i<N> or r<N>: `<id>.trailer.md`, else `<id>.md`."""
        return named(self.folder / FOLDERS[item_id[0]], item_id)

    def ids(self, prefix: str) -> list[str]:
        """The item ids of one kind, in their numbers' order."""
        return numbered(self.folder / FOLDERS[prefix], prefix)

    def asks_folder(self, item_id: str) -> Path:
        """Where the asks of an inbox item are: inbox/i<N>/asks/."""
        return self.folder / 'inbox' / item_id / 'asks'

    def has(self, item_id: str) -> bool:
        return bool(re.fullmatch(r'[sdir]\d+', item_id or '')) and self.path(item_id).is_file()


def role_path(place: Place) -> str:
    """The role's path, relative to the workspace, without its trailing slash."""
    from ..roles import Roles
    from ..workspace import Workspace
    try:
        path = Roles(place.context, Workspace(place.root)).get('task', 'path')
    except Exception:  # a broken config must not stop a hook; the default holds
        path = ''
    return (path or DEFAULT_PATH).strip('/')


def folder_of(place: Place, package: str, name: str) -> Path:
    return place.root / role_path(place).replace('<package>', package).replace('<name>', name)


def every(place: Place) -> list[Task]:
    """The workspace's tasks (a folder of the role with a task.md), sorted by id."""
    pattern = role_path(place)
    if '<name>' not in pattern:
        return []
    shape = re.compile(re.escape(pattern).replace(re.escape('<package>'), '(?P<package>[^/]+)')
                       .replace(re.escape('<name>'), '(?P<name>[^/]+)') + r'\Z')
    found = []
    for folder in place.root.glob(pattern.replace('<package>', '*').replace('<name>', '*')):
        file = task_file(folder)
        match = shape.match(str(folder.relative_to(place.root)))
        if file and match:
            package = match.groupdict().get('package') or read(file)[0].get('package') or ''
            found.append(Task(place, package, match['name'], file.parent))
    return sorted(found, key=lambda t: t.id)


def find(place: Place, key: str) -> Task:
    """The task `<package>/<name>`, or `<name>` when one task of the workspace has that name."""
    if '/' in key:
        package, name = key.rsplit('/', 1)
        folder = folder_of(place, package, name)
        if task_file(folder):
            return Task(place, package, name, folder)
        raise TaskError(f'ws task: no task {key} in {place.short(place.root)} (ws task list)')
    named = [t for t in every(place) if t.name == key]
    if len(named) == 1:
        return named[0]
    if named:
        raise TaskError(f'ws task: {key} names {len(named)} tasks ({", ".join(t.id for t in named)}): give '
                        '<package>/<name>')
    raise TaskError(f'ws task: no task {key} in {place.short(place.root)} (ws task list)')


def check_name(what: str, value: str) -> None:
    if not NAME.match(value or ''):
        raise TaskError(f'ws task: {what} {value!r} is not a name (lowercase letters, digits, dots, dashes, '
                        'underscores)')


class Changes:
    """What one locked block did: the files it made, and the document each trackable file it wrote had before."""

    def __init__(self, folder: Path):
        self.folder = folder
        self.made: list[Path] = []
        self.before: dict[Path, str] = {}

    def undo(self) -> None:
        """Removes the files the block made, under either name, then the folders inside the task folder it left
        empty. The task folder and its `.lock` stay: another command may be waiting on that lock, and once it gets it
        it must find the folder, and the lock file every later command opens (a folder with no task.md is no task)."""
        for path in self.made:
            for each in (path, path.with_name(path.name[:-len('.md')] + SUFFIX)):
                with contextlib.suppress(FileNotFoundError):
                    each.unlink()
        for folder in sorted({p.parent for p in self.made} - {self.folder}, key=lambda p: -len(p.parts)):
            with contextlib.suppress(OSError):
                folder.rmdir()

    def record(self) -> None:
        """One mdtrack round for each trackable file whose document the block changed, under one round id."""
        message, environ = _running.get()
        mdtrack = shutil.which('mdtrack', path=environ.get('PATH', ''))
        changed = [p for p, before in self.before.items() if p.is_file() and split(p.read_text())[0] != before]
        if not mdtrack or not changed:
            return
        round_id = f'ws-task-{secrets.token_hex(4)}'
        failed = []
        for path in changed:
            done = subprocess.run([mdtrack, 'commit', '-m', message, '--round', round_id, str(path)],
                                  capture_output=True, text=True, env=environ)
            if done.returncode:
                failed.append(f'{path}: {done.stderr.strip() or done.stdout.strip()}')
        if failed:
            raise TaskError('ws task: mdtrack commit failed, the change is written without its round: '
                            + '; '.join(failed))


_changes: Changes | None = None   # the locked block running; blocks never nest (a second flock would wait forever)
_running = contextvars.ContextVar('running', default=('ws task', os.environ))


@contextlib.contextmanager
def running(command: str, environ):
    """Names the command whose writes follow (the message of their rounds) and the environment mdtrack runs in."""
    token = _running.set((command, dict(environ)))
    try:
        yield
    finally:
        _running.reset(token)


@contextlib.contextmanager
def locked(folder: Path):
    """Holds the task folder's lock (`.lock`) while its files are read, checked and written. When the block ends, the
    trackable files it changed get their round; when it fails, the files it made are removed."""
    global _changes
    folder.mkdir(parents=True, exist_ok=True)
    fd = os.open(folder / '.lock', os.O_RDWR | os.O_CREAT, 0o644)
    changes = _changes = Changes(folder)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        try:
            yield
        except BaseException:
            changes.undo()
            with contextlib.suppress(TaskError):
                changes.record()
            raise
        changes.record()
    finally:
        _changes = None
        os.close(fd)  # closing releases the lock


def create(path: Path) -> None:
    """Creates an empty file with O_EXCL (FileExistsError when it is there), removed again if the block fails."""
    os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644))
    if _changes is not None:
        _changes.made.append(path)


def split(text: str) -> tuple[str, str]:
    """(document, trailer) of a file's text: the trailer runs from its last line reading exactly `<!-- trailer v1` to
    the end, provided the file's last line reads exactly `-->`; '' when it has none (a document quoting the marker
    has none). The blank line before it belongs to neither."""
    found = list(TRAILER.finditer(text))
    if not found or not TRAILER_END.search(text):
        return text, ''
    start = found[-1].start()
    return text[:start].rstrip('\n') + '\n', text[start:]


def read(path: Path) -> tuple[dict, str]:
    """(fields, body) of a file, its trailer left out."""
    try:
        return frontmatter.read(split(Path(path).read_text())[0])
    except FileNotFoundError:
        raise TaskError(f'ws task: {path} is gone')


NO_LOCKS = (errno.ENOLCK, errno.EOPNOTSUPP, errno.EINVAL, errno.EBADF)
_warned: set[Path] = set()


@contextlib.contextmanager
def trailer_locked(path: Path):
    """Holds the trailer lock of `path`: flock on the folder that holds it, at its real place, the lock mdtrailer,
    mdnotes and mdtrack take around their own read and rename (mdtrailer 0.3.0 on). Taken here without mdtrailer, so
    it holds whatever version is installed. Waits up to MDTRAILER_LOCK_WAIT seconds (10), then fails with nothing
    written; on a filesystem without locks, writes without one. Never held while ws runs mdtrack, which takes it
    itself: a second flock from this process would wait for the first."""
    folder = Path(os.path.realpath(path)).parent   # the real file's folder, the one mdtrailer's tools lock
    environ = _running.get()[1]
    given = environ.get('MDTRAILER_LOCK_WAIT', '10')
    try:
        wait = max(float(given), 0)
    except ValueError:
        raise TaskError(f'ws task: MDTRAILER_LOCK_WAIT is a number of seconds, not {given!r}')
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    try:
        end = time.monotonic() + wait
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= end:
                    raise TaskError(f'ws task: {path}: another writer has held the lock of {path.parent} for '
                                    f'{wait:g} s; nothing was written, run the command again')
                time.sleep(0.05)
            except OSError as e:
                if e.errno not in NO_LOCKS:
                    raise
                if folder not in _warned:
                    _warned.add(folder)
                    print(f'ws task: {path.parent}: this filesystem takes no locks; writing without one',
                          file=sys.stderr)
                break
        yield
    finally:
        os.close(fd)  # closing releases the lock


def write(path: Path, fields: dict, body: str, order) -> None:
    """Writes a file whole, through a temporary file renamed over it, under the trailer lock (`trailer_locked`) from
    the read to the rename, so a note mdnotes writes meanwhile waits and is kept; the trailer the file has on disk
    follows the new text byte for byte. An mdnotes older than the lock writes without it: for that one, when the
    file changed between the read and a last check just before the rename, the write starts again from the file as
    it is then."""
    text = frontmatter.write(fields, body, order)
    path.parent.mkdir(parents=True, exist_ok=True)
    with trailer_locked(path):
        for _ in range(TRIES):
            old = path.read_text() if path.is_file() else ''
            document, trailer = split(old)
            if _changes is not None and path.name.endswith(SUFFIX):
                _changes.before.setdefault(path, document)
            fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=f'.{path.name}.')
            try:
                with os.fdopen(fd, 'w') as out:
                    out.write(text.rstrip('\n') + '\n\n' + trailer if trailer else text)
                os.chmod(temporary, path.stat().st_mode & 0o7777 if path.is_file() else 0o644)
                if (path.read_text() if path.is_file() else '') == old:
                    os.replace(temporary, path)
                    return
            finally:
                with contextlib.suppress(FileNotFoundError):
                    os.unlink(temporary)
        raise TaskError(f'ws task: {path} kept changing while ws task wrote it ({TRIES} tries): run the command again')


def has_mdtrack(place: Place) -> bool:
    return bool(shutil.which('mdtrack', path=place.context.environ.get('PATH', '')))


def track(place: Place, path: Path) -> Path:
    """Makes a new file trackable with `mdtrack init`, which renames it `<name>.trailer.md`: the path it has then. A
    file already trackable, or mdtrack not installed, keeps its path."""
    if path.name.endswith(SUFFIX):
        return path
    environ = dict(place.context.environ)
    if not shutil.which('mdtrack', path=environ.get('PATH', '')):
        return path
    done = subprocess.run(['mdtrack', 'init', str(path)], capture_output=True, text=True, env=environ)
    trackable = path.with_name(path.name[:-len('.md')] + SUFFIX)
    if _changes is not None and trackable.is_file():
        _changes.before.setdefault(trackable, split(trackable.read_text())[0])   # init's round holds the text
    if done.returncode or not trackable.is_file():
        raise TaskError(f'ws task: mdtrack init {place.short(path)}: {done.stderr.strip() or done.stdout.strip()}')
    return trackable


def new_file(task: Task, prefix: str) -> tuple[str, Path]:
    """Takes the next number of an item kind by creating its file with O_EXCL: (id, path). A number taken meanwhile
    moves to the next, so two writers never share one. The file is empty until the caller writes it."""
    return take(task.folder / FOLDERS[prefix], prefix)


def numbered(folder: Path, prefix: str) -> list[str]:
    """The ids `<prefix><N>` of the files `<prefix><N>.md` or `<prefix><N>.trailer.md` of a folder, in their numbers'
    order."""
    found = set()
    for path in folder.glob(f'{prefix}*.md') if folder.is_dir() else []:
        match = re.fullmatch(rf'{prefix}(\d+)(?:\.trailer)?\.md', path.name)
        if match:
            found.add(int(match[1]))
    return [f'{prefix}{n}' for n in sorted(found)]


def take(folder: Path, prefix: str) -> tuple[str, Path]:
    """Creates the next `<prefix><N>.md` of a folder with O_EXCL: (id, path)."""
    folder.mkdir(parents=True, exist_ok=True)
    taken = numbered(folder, prefix)
    number = int(taken[-1][len(prefix):]) + 1 if taken else 1
    while True:
        path = folder / f'{prefix}{number}.md'
        if (folder / f'{prefix}{number}{SUFFIX}').exists():
            number += 1
            continue
        try:
            create(path)
            return f'{prefix}{number}', path
        except FileExistsError:
            number += 1


def number(item_id: str) -> int:
    match = re.fullmatch(r'[a-z](\d+)', item_id or '')
    return int(match[1]) if match else 0
