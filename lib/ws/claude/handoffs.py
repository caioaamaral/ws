"""Handoffs asked from inside a session.

`ws claude fork` run inside a session cannot start Claude in its place: it writes a handoff, the brief of the new
fork, with `for` (its name), `entrypoint`, `topic`, `goal`, `paths` and a state in its frontmatter, and prints the
command that starts it. A ws window offers to start it (`list --json`, `handoff --list`); `fork --handoff` marks it
started.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shlex
from pathlib import Path

from ..config import ConfigFile
from ..lib import frontmatter
from .place import ClaudeError, Place
from .registry import load
from .requests import change_file
from .text import now_iso

FIELDS = ('from', 'for', 'entrypoint', 'topic', 'goal', 'paths', 'task', 'subtask', 'lead', 'asked', 'state', 'taken',
          'taken_by', 'started', 'declined', 'reason')
STATES = ('pending', 'taken', 'started', 'declined')
TASK_FIELDS = ('task', 'subtask', 'lead')  # only in a handoff written by `fork --task`
LEGACY = Path('.claude') / 'handoffs'

log = logging.getLogger('ws.claude.handoffs')


def role_dir(place: Place) -> Path:
    """Where ws writes a handoff, relative to the workspace: the folder of the instance's `role.handoff.path`
    (~/ws/.ws/config, `.ws/agents/handoffs/<name>.md`), `.ws/agents/handoffs` when the instance does not say."""
    path = ConfigFile(place.context.home / '.ws' / 'config', strict=False).get('role.handoff.path') or ''
    return Path(path).parent if path else Path('.ws') / 'agents' / 'handoffs'


def folder(place: Place) -> Path:
    """The folder ws writes handoffs to (the handoff role's)."""
    return place.root / role_dir(place)


def folders(place: Place) -> list[Path]:
    """The folders handoffs are read from: the role's, then `.claude/handoffs/`, where hand-written ones stay until
    the migration moves them."""
    first = folder(place)
    legacy = place.root / LEGACY
    return [first] if legacy == first else [first, legacy]


def file_name(entry: dict, topic: str) -> str:
    """`<package>-<topic>.md` for a package entrypoint (`caioaamaral/ws` -> `ws-<topic>.md`), `<topic>.md` for the
    workspace's own."""
    topic = topic.split(':')[-1]
    if entry.get('scope') and entry['scope'] != 'workspace':
        return f"{entry['scope'].replace('_', '-')}-{topic}.md"
    return f'{topic}.md'


def start_command(place: Place, fields: dict, path: Path) -> str:
    """The line that starts the handoff's fork from any shell."""
    root = place.root
    words = ['ws', '-C', str(root), 'claude', 'fork', fields.get('entrypoint') or '', fields.get('topic') or '']
    try:
        rel = str(Path(path).relative_to(root))
    except ValueError:
        rel = str(path)
    words += ['--handoff', rel]
    if fields.get('for') and fields['for'] != f"{fields.get('entrypoint')}:{fields.get('topic')}":
        words += ['--name', fields['for']]
    if fields.get('goal'):
        words += ['--goal', fields['goal']]
    if fields.get('paths'):
        words += ['--paths'] + list(fields['paths'])
    words += task_words(fields)
    return ' '.join(shlex.quote(word) for word in words + ['--start'])


def task_words(fields: dict) -> list[str]:
    """`--task <t> [--subtask s<N>] [--lead]` of a handoff's (or fork's) task fields; [] without a task."""
    if not fields.get('task'):
        return []
    words = ['--task', fields['task']]
    if fields.get('subtask'):
        words += ['--subtask', fields['subtask']]
    if fields.get('lead'):
        words.append('--lead')
    return words


def task_defaults(path: Path) -> tuple[str | None, str | None, bool]:
    """(task, subtask, lead) a handoff written by `fork --task` from inside a session names in its frontmatter."""
    fields = frontmatter.read(path.read_text())[0]
    task = fields.get('task') if isinstance(fields.get('task'), str) else None
    subtask = fields.get('subtask') if isinstance(fields.get('subtask'), str) else None
    return task or None, subtask or None, fields.get('lead') is True


def as_object(place: Place, path: Path, registry: dict) -> dict | None:
    """An open handoff as tools see it (`handoff --list --json`, `list --json`): one with `for` in its frontmatter,
    pending or taken, whose fork no one started yet; None otherwise."""
    try:
        fields, _ = frontmatter.read(Path(path).read_text())
    except OSError:
        return None
    if not fields.get('for') or fields.get('state') not in ('pending', 'taken'):
        return None
    root = place.root
    rel = str(Path(path).relative_to(root)) if Path(path).is_relative_to(root) else str(path)
    if any(f.get('handoff') == rel for f in registry['forks'].values()):
        return None
    out = {'name': Path(path).stem, 'path': rel}
    for key in FIELDS:
        if key not in ('started',) and (key not in TASK_FIELDS or fields.get('task')):
            out[key] = fields.get(key)
    out['paths'] = list(out['paths'] or [])
    out['command'] = start_command(place, fields, path)
    return out


def read_all(place: Place, registry: dict | None = None) -> list[dict]:
    registry = registry or load(place.registry_file)
    found = sorted(p for d in folders(place) for p in d.glob('*.md')
                   if not p.name.startswith('.') and p.name != 'README.md')
    return [h for h in (as_object(place, p, registry) for p in found) if h]


def find(place: Place, key: str) -> Path:
    path = Path(key)
    candidates = [path if path.is_absolute() else place.root / path]
    candidates += [d / name for d in folders(place) for name in (f'{key}.md', key)]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise ClaudeError(f'ws claude: no handoff {key} in {place.short_rel(folder(place))}')


def listing(place: Place, as_json: bool) -> str:
    handoffs = read_all(place)
    if as_json:
        return json.dumps(handoffs, indent=2, ensure_ascii=False)
    lines = [f"{h['name']}  {h['state']}  {h['for']}, from {h.get('from') or 'the user'}: {h.get('goal') or ''}"
             for h in handoffs]
    if not handoffs:
        lines.append('no open handoffs')
    return '\n'.join(lines)


def change(place: Place, key: str, action: str, reason: str | None = None, by: str | None = None) -> str:
    """Moves a handoff to another state: `take` (from pending), `back` (taken to pending) or `decline`."""
    path = find(place, key)
    now = now_iso()
    if action == 'take':
        def edit(fields):
            if not fields.get('for'):
                return f'{place.short_rel(path)} names no fork (`for`): start it with ws claude fork --handoff'
            if fields.get('state') != 'pending':
                return f"the handoff {path.stem} is {fields.get('state')}, not pending"
            fields.update(state='taken', taken=now,
                          taken_by=by or place.env('CLAUDE_CODE_SESSION_ID') or f'pid {os.getppid()}')
    elif action == 'back':
        def edit(fields):
            if fields.get('state') != 'taken':
                return f"the handoff {path.stem} is {fields.get('state')}, not taken"
            fields.pop('taken', None)
            fields.pop('taken_by', None)
            fields['state'] = 'pending'
            if reason:
                fields['reason'] = reason
    else:
        def edit(fields):
            if fields.get('state') not in ('pending', 'taken'):
                return f"the handoff {path.stem} is {fields.get('state')}, not open"
            fields.update(state='declined', declined=now)
            if reason:
                fields['reason'] = reason
    fields = change_file(place, path, edit, FIELDS)
    return f"handoff {path.stem}: {fields['state']}"


def mark_started(place: Place, path: Path) -> None:
    """`fork --handoff` started its fork: a handoff written for one (`for`) is marked started, unless declined."""
    try:
        fields, _ = frontmatter.read(Path(path).read_text())
    except OSError:
        return
    if not fields.get('for') or fields.get('state') == 'declined':
        return

    def edit(f):
        if f.get('state') == 'declined':
            return None
        f.update(state='started', started=now_iso())
        f.pop('taken_by', None)
    change_file(place, path, edit, FIELDS)


def goal_of(path: Path) -> str | None:
    """The goal a handoff states: its title without the "Handoff:" prefix."""
    for line in path.read_text().splitlines():
        if line.startswith('# '):
            return re.sub(r'^Handoff:\s*', '', line[2:]).strip()
    return None


def defaults(place: Place, path: Path) -> tuple[str | None, list[str] | None]:
    """(goal, paths) a handoff's writer filled in its frontmatter, the defaults of fork's missing --goal and --paths;
    None for one absent. `paths` is read as a JSON list, a YAML flow list of plain globs
    (`[src/a/**, docs/**]`) or a block list; a value that is not one line of text, or not a list of globs, is left
    out with a warning."""
    fields = frontmatter.read(path.read_text())[0]
    goal, paths = fields.get('goal'), fields.get('paths')
    if goal is not None and not (isinstance(goal, str) and goal.strip() and '\n' not in goal):
        log.warning('%s: its goal is not one line of text; the title is the goal', place.short_rel(path))
        goal = None
    if isinstance(paths, str) and paths.startswith('[') and paths.endswith(']'):
        paths = [word.strip().strip('\'"') for word in paths[1:-1].split(',') if word.strip()]
    if paths is not None and not (isinstance(paths, list) and all(isinstance(g, str) and g.strip() for g in paths)):
        log.warning("%s: its paths are not a list of globs; the entrypoint's bounds apply", place.short_rel(path))
        paths = None
    return goal, paths or None
