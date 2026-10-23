"""What `ws bootstrap` sets up for documents (`ws document --setup`, not a public command).

git: in each repository under the workspaces and the instance that holds a trackable file, packages excluded,
`mdtrack git-setup` (the merge driver) and a diff driver whose textconv is `mdtrailer cat` (else `mdtrack cat`), so
`git diff` and `git log -p` show documents without their trailer. Each half needs its tool, and is skipped with a
note without it.

mdquill: `.ws/mdquill` added to the folder names mdquill looks for (`[lookup] dirs` of its user config), so it finds
a workspace's and the instance's kinds alone (the package's ADR 0002); and `[kind "<k>"] via = ws document write` in
the instance's scope for the kinds of its folder roles (a plan, a report): started with `mdquill write` alone, such a
document would miss its place, its template's other files and `mdtrack init`. mdquill applies a kind's guard to the
kinds that extend it too.

Each step says what it set, and its notes, through `say` as it goes.
"""
from __future__ import annotations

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
from .write import VIA

ATTR_DIFF = '*.trailer.md diff=mdtrailer'
MDQUILL_DIR = '.ws/mdquill'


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
    env = context.environ
    home = Path(env.get('MDQUILL_HOME') or Path(env.get('XDG_CONFIG_HOME') or context.user_home / '.config') / 'mdquill')
    config = ConfigFile(home / 'config')
    dirs = (config.get('lookup.dirs') or '').split()
    if MDQUILL_DIR not in dirs:
        _set(config, 'lookup.dirs', ' '.join((dirs or ['.mdquill']) + [MDQUILL_DIR]))
        say(f'set {context.shown(config.path)}: [lookup] dirs += {MDQUILL_DIR}')
    guard_folder_kinds(context, say)


def guard_folder_kinds(context: Context, say: Callable[[str], None]) -> None:
    if not (context.home / '.ws' / 'config').is_file():
        return
    roles = Roles(context)
    kinds = {roles.get(role, 'kind') for role in roles.names() if roles.get(role, 'shape') == 'folder'} - {''}
    config = ConfigFile(context.home / MDQUILL_DIR / 'config')
    for kind in sorted(kinds):
        if config.get(f'kind.{kind}.via') == VIA:
            continue
        _set(config, f'kind.{kind}.via', VIA)
        say(f'set {context.shown(config.path)}: [kind "{kind}"] via = {VIA}')
