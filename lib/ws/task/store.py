"""Where a workspace's tasks are, and how their files are read, numbered and written.

The task folder comes from the role `task` (`role.task.path` of the instance's or the workspace's .ws/config), with
`tasks/<package>/<name>/` when no role says. A task is named `<package>/<name>`, or `<name>` alone when it is the only
one of that name in the workspace.
"""
from __future__ import annotations

import contextlib
import fcntl
import os
import re
from pathlib import Path

from . import TaskError
from ..claude.place import Place
from ..lib import frontmatter
from ..lib.files import atomic_write

DEFAULT_PATH = 'tasks/<package>/<name>/'
GATES = {'G0': 'spec', 'G1': 'decomposition', 'G2': 'contracts', 'G3': 'integration'}
TASK_STATES = ('spec', 'active', 'done', 'closed')
GATE_STATES = ('pending', 'open', 'approved', 'changes')
SUBTASK_STATES = ('proposed', 'active', 'done', 'parked')
ITEM_TYPES = ('gate', 'contract', 'subtask-proposal', 'decision-batch', 'criterion')
ITEM_STATES = ('open', 'approved', 'changes', 'parked')
DECISION_STATES = ('taken', 'vetoed')
VERDICTS = ('pass', 'changes', 'escalate')
SEVERITIES = ('high', 'medium', 'low')

TASK_FIELDS = ('kind', 'name', 'package', 'goal', 'lead', 'status', 'acceptance', 'gates', 'created', 'closed',
               'reason')
SUBTASK_FIELDS = ('kind', 'id', 'title', 'parent', 'fork', 'paths', 'test', 'status', 'why', 'proposed_by', 'item',
                  'created', 'answered', 'note', 'done')
ITEM_FIELDS = ('kind', 'id', 'task', 'type', 'gate', 'title', 'from', 'blocks', 'refs', 'evidence', 'range', 'status',
               'note', 'comments', 'created', 'answered', 'answered_by', 'vetoed', 'supersedes', 'superseded_by')
DECISION_FIELDS = ('id', 'title', 'subtask', 'status', 'by', 'created', 'vetoed')
REVIEW_FIELDS = ('kind', 'id', 'item', 'subtask', 'range', 'verdict', 'criteria', 'findings', 'by', 'created')

# The folder and file prefix of each numbered item.
FOLDERS = {'s': 'subtasks', 'd': 'decisions', 'i': 'inbox', 'r': 'reviews'}
NAME = re.compile(r'[a-z0-9][a-z0-9._-]*\Z')


class Task:
    """One task: its workspace (a Place), package, name and folder."""

    def __init__(self, place: Place, package: str, name: str, folder: Path):
        self.place, self.package, self.name, self.folder = place, package, name, folder

    @property
    def id(self) -> str:
        return f'{self.package}/{self.name}'

    @property
    def file(self) -> Path:
        return self.folder / 'task.md'

    def path(self, item_id: str) -> Path:
        """The file of s<N>, d<N>, i<N> or r<N>."""
        return self.folder / FOLDERS[item_id[0]] / f'{item_id}.md'

    def ids(self, prefix: str) -> list[str]:
        """The item ids of one kind, in their numbers' order."""
        found = []
        for path in (self.folder / FOLDERS[prefix]).glob(f'{prefix}*.md'):
            match = re.fullmatch(rf'{prefix}(\d+)\.md', path.name)
            if match:
                found.append(int(match[1]))
        return [f'{prefix}{n}' for n in sorted(found)]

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
    for file in place.root.glob(pattern.replace('<package>', '*').replace('<name>', '*') + '/task.md'):
        match = shape.match(str(file.parent.relative_to(place.root)))
        if match:
            package = match.groupdict().get('package') or read(file)[0].get('package') or ''
            found.append(Task(place, package, match['name'], file.parent))
    return sorted(found, key=lambda t: t.id)


def find(place: Place, key: str) -> Task:
    """The task `<package>/<name>`, or `<name>` when one task of the workspace has that name."""
    if '/' in key:
        package, name = key.rsplit('/', 1)
        folder = folder_of(place, package, name)
        if (folder / 'task.md').is_file():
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


@contextlib.contextmanager
def locked(folder: Path):
    """Holds the task folder's lock (`.lock`) while its files are read, checked and written."""
    folder.mkdir(parents=True, exist_ok=True)
    fd = os.open(folder / '.lock', os.O_RDWR | os.O_CREAT, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)  # closing releases the lock


def read(path: Path) -> tuple[dict, str]:
    try:
        return frontmatter.read(Path(path).read_text())
    except FileNotFoundError:
        raise TaskError(f'ws task: {path} is gone')


def write(path: Path, fields: dict, body: str, order) -> None:
    """Writes a file whole, through a temporary file renamed over it."""
    atomic_write(path, frontmatter.write(fields, body, order))


def new_file(task: Task, prefix: str) -> tuple[str, Path]:
    """Takes the next number of an item kind by creating its file with O_EXCL: (id, path). A number taken meanwhile
    moves to the next, so two writers never share one. The file is empty until the caller writes it."""
    return take(task.folder / FOLDERS[prefix], prefix)


def numbered(folder: Path, prefix: str) -> list[str]:
    """The ids `<prefix><N>` of the files `<prefix><N>.md` of a folder, in their numbers' order."""
    found = []
    for path in folder.glob(f'{prefix}*.md') if folder.is_dir() else []:
        match = re.fullmatch(rf'{prefix}(\d+)\.md', path.name)
        if match:
            found.append(int(match[1]))
    return [f'{prefix}{n}' for n in sorted(found)]


def take(folder: Path, prefix: str) -> tuple[str, Path]:
    """Creates the next `<prefix><N>.md` of a folder with O_EXCL: (id, path)."""
    folder.mkdir(parents=True, exist_ok=True)
    taken = numbered(folder, prefix)
    number = int(taken[-1][len(prefix):]) + 1 if taken else 1
    while True:
        path = folder / f'{prefix}{number}.md'
        try:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644))
            return f'{prefix}{number}', path
        except FileExistsError:
            number += 1


def number(item_id: str) -> int:
    match = re.fullmatch(r'[a-z](\d+)', item_id or '')
    return int(match[1]) if match else 0
