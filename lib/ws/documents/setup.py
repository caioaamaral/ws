"""What `ws bootstrap` sets up for documents (`ws document --setup`, not a public command).

git: in each repository under the workspaces and the instance that holds a trackable file, packages excluded,
`mdtrack git-setup` (the merge driver) and a diff driver whose textconv is `mdtrailer cat` (else `mdtrack cat`), so
`git diff` and `git log -p` show documents without their trailer. Each half needs its tool, and is skipped with a
note without it.

mdquill: `.ws/mdquill` added to the folder names mdquill looks for (`[lookup] dirs` of its user config), so it finds
a workspace's and the instance's kinds alone (the package's ADR 0002); and `[kind "<k>"] via = ws document write` in
the instance's scope for the kinds of its folder roles (a plan, a report): started with `mdquill write` alone, such a
document would miss its place, its template's other files and `mdtrack init`. A role made by a command (`made-by`)
gets that command as its kind's `via` instead. mdquill applies a kind's guard to the kinds that extend it too.

The lookup policy, as lines of the scopes' configs that mdquill's walk reads (`lookup_lines`, run by `ws
housekeeping`): `[lookup] root = true` in the instance's scope, so the walk from a document ends there, with
`order = outer-first` when the instance's `lookup.order` is instance-first; and `root = true` in an isolated
workspace's scope, so it reads nothing of the instance. A workspace that is not isolated has no `root` line.

Each step says what it set, and its notes, through `say` as it goes.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Callable

from . import INSTALL, DocumentError
from .markdown import PRUNE, SUFFIX, roots
from ..config import ConfigError, ConfigFile
from ..context import Context
from ..roles import Roles
from ..workspace import Workspace
from .table import MDQUILL_DIR, scope, user_config
from .write import VIA

ATTR_DIFF = '*.trailer.md diff=mdtrailer'


def _git(*args: str) -> str:
    result = subprocess.run(['git', *args], capture_output=True, text=True)
    return result.stdout.strip() if result.returncode == 0 else ''


def repositories(context: Context) -> list[str]:
    """The git repositories, packages excluded, that hold a trackable file."""
    tops, packages = roots(context)
    found: list[str] = []
    for top in tops:
        for folder, dirs, names in os.walk(top):
            here = Path(folder)
            dirs[:] = [name for name in dirs if name not in PRUNE and here / name not in packages]
            if any(name.endswith(SUFFIX) for name in names):
                repo = _git('-C', folder, 'rev-parse', '--show-toplevel')
                if repo and repo not in found and not any(package == Path(repo) or package in Path(repo).parents
                                                          for package in packages):
                    found.append(repo)
    return found


def git_setup(context: Context, say: Callable[[str], None]) -> None:
    repos = repositories(context)
    path = context.environ.get('PATH')
    merge = shutil.which('mdtrack', path=path)
    cat = shutil.which('mdtrailer', path=path) and 'mdtrailer cat' or merge and 'mdtrack cat'
    if repos and not merge:
        say(f'note: mdtrack is not installed, no merge driver for trackable files: {INSTALL["mdtrack"]}')
    if repos and not cat:
        say('note: neither mdtrailer nor mdtrack is installed, git diff shows trailers: '
                     f'{INSTALL["mdtrailer"]}')
    for repo in repos:
        changes = []
        if merge and not _git('-C', repo, 'config', 'merge.mdtrack.driver'):
            changes.append('merge driver')
        attrs = Path(repo) / '.gitattributes'
        have = attrs.read_text() if attrs.exists() else ''
        if cat and (_git('-C', repo, 'config', 'diff.mdtrailer.textconv') != cat or ATTR_DIFF not in have.split('\n')):
            changes.append(f'diff driver ({cat})')
        if not changes:
            continue
        say(f'set {context.shown(repo)}: {", ".join(changes)}')
        if merge:
            out = subprocess.run(['mdtrack', 'git-setup', repo], capture_output=True, text=True)
            if out.returncode:
                raise DocumentError(f'mdtrack git-setup {repo}: {out.stderr.strip()}')
        if cat:
            done = subprocess.run(['git', '-C', repo, 'config', 'diff.mdtrailer.textconv', cat],
                                  capture_output=True, text=True)
            if done.returncode:
                raise DocumentError(f'git -C {repo} config diff.mdtrailer.textconv: {done.stderr.strip()}')
            have = attrs.read_text() if attrs.exists() else ''
            if ATTR_DIFF not in have.split('\n'):
                attrs.write_text(have + ('' if not have or have.endswith('\n') else '\n') + ATTR_DIFF + '\n')


def _set(config: ConfigFile, name: str, value: str) -> None:
    """A key of mdquill's config set; what refuses it (several values) fails the step, naming the file."""
    try:
        config.set(name, value)
    except ConfigError as error:
        raise DocumentError(f'{config.path}: {error}') from error


def mdquill_setup(context: Context, say: Callable[[str], None]) -> None:
    if not shutil.which('mdquill', path=context.environ.get('PATH')):
        return
    config = ConfigFile(user_config(context))
    dirs = (config.get('lookup.dirs') or '').split()
    if MDQUILL_DIR not in dirs:
        _set(config, 'lookup.dirs', ' '.join((dirs or ['.mdquill']) + [MDQUILL_DIR]))
        say(f'set {context.shown(config.path)}: [lookup] dirs += {MDQUILL_DIR}')
    guard_folder_kinds(context, say)


def guard_folder_kinds(context: Context, say: Callable[[str], None]) -> None:
    if not (context.home / '.ws' / 'config').is_file():
        return
    roles = Roles(context)
    vias: dict[str, dict[str, str]] = {}
    for role in roles.names():
        kind, via = roles.get(role, 'kind'), roles.made_by(role)
        if kind and (via or roles.get(role, 'shape') == 'folder'):
            vias.setdefault(kind, {})[role] = via or VIA
    config = ConfigFile(context.home / MDQUILL_DIR / 'config')
    for kind, by_role in sorted(vias.items()):
        if len(set(by_role.values())) > 1:
            said = ', '.join(f'{role} ({via})' for role, via in by_role.items())
            say(f'note: the roles {said} share the kind {kind!r} but not its command: its guard is left as it is')
            continue
        via = next(iter(by_role.values()))
        if config.get(f'kind.{kind}.via') == via:
            continue
        _set(config, f'kind.{kind}.via', via)
        say(f'set {context.shown(config.path)}: [kind "{kind}"] via = {via}')


def lookup_wanted(context: Context, workspace: Workspace) -> dict[str, str | None]:
    """The `[lookup]` lines the workspace's scope should hold, None for a line it should not have."""
    if workspace.kind == 'instance':
        order = Roles(context).lookup('order')
        return {'lookup.root': 'true', 'lookup.order': 'outer-first' if order == 'instance-first' else None}
    return {'lookup.root': 'true' if workspace.isolated else None}


def hidden_rows(context: Context, root: Path) -> list[str]:
    """mdquill check's warnings, run above a new root, about the rows of documents under it that a table above holds:
    the root hides them from now on."""
    out = subprocess.run(['mdquill', 'check', str(root.parent), '--json'], capture_output=True, text=True,
                         env=context.environ)
    try:
        warnings = json.loads(out.stdout).get('warnings') or []
    except (ValueError, AttributeError):
        return []
    inside = (str(root) + os.sep, context.shown(root) + os.sep)
    return [warning for warning in warnings if 'out of the document' in warning and warning.startswith(inside)]


def lookup_lines(context: Context, workspace: Workspace, fix: bool) -> list[tuple[str, str]]:
    """The lookup policy's lines in the workspace's scope config, checked and, with fix, written; (tag, text) pairs,
    tag ok, fixed, problem or note. Nothing without mdquill. A root written in a workspace is followed by mdquill
    check above it, whose rows it hides are notes (the instance has only the user's scope above it)."""
    if not shutil.which('mdquill', path=context.environ.get('PATH')):
        return []
    path = scope(workspace.root) / 'config'
    config = ConfigFile(path)
    have = {name: config.get(name) for name in lookup_wanted(context, workspace)}
    have['lookup.root'] = 'true' if config.get_bool('lookup.root') else None
    wrong = {name: value for name, value in lookup_wanted(context, workspace).items() if have[name] != value}
    shown = context.shown(path)
    if not wrong:
        lines = ', '.join(f'{name.split(".")[1]} = {value}' for name, value in have.items() if value)
        return [('ok', f'mdquill lookup: {lines or "no root line"} ({shown})')]
    said = ', '.join(f'{name.split(".")[1]} = {value}' if value else f'no {name.split(".")[1]} line'
                     for name, value in wrong.items())
    if not fix:
        return [('problem', f'mdquill lookup: {shown} should have {said} (fix: ws housekeeping)')]
    path.parent.mkdir(parents=True, exist_ok=True)
    for name, value in wrong.items():
        if value is None:
            config.unset(name, every=True)
        else:
            _set(config, name, value)
    found = [('fixed', f'mdquill lookup: {said} in {shown}')]
    if wrong.get('lookup.root') and workspace.kind != 'instance':
        found += [('note', f'{warning}') for warning in hidden_rows(context, workspace.root)]
    return found
