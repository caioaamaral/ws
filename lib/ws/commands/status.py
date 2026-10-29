"""ws status: what is not committed or not pushed in the workspace's repository (on the instance, every one's).

Usage: ws status [--short]
One line per repository: its branch, the files changed or not tracked yet, the commits not pushed (or "no remote",
"no upstream"), and "clean" when there is nothing; the files follow, as git status --short shows them, unless
--short. On the instance: its own repository, then each workspace it lists ([workspace "<name>"]), each one found
under it that it does not list, and each one listed but missing. Only the workspaces' own repositories: the
packages in src/ have theirs (git -C src/<package> status). Exits 1 when something is not committed or not pushed.
"""
from __future__ import annotations

import logging
import os
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator

from .. import console
from ..context import Context
from ..workspace import Workspace, Workspaces, is_workspace

log = logging.getLogger('ws.commands.status')
HELP = __doc__.split('\n', 2)[2].rstrip('\n')
INDENT = ' ' * 17  # the files under a repository's line
NOTE = ' ' * 15  # the note under a workspace the instance does not list
FILES_SHOWN = 40


class GitFailed(Exception):
    """A git command the report cannot do without failed; the exit code is git's, as the bash's `set -e` had it."""

    def __init__(self, code: int):
        super().__init__(code)
        self.code = code


def git(folder: str, *args: str, check: bool = False, quiet: bool = True) -> subprocess.CompletedProcess:
    """`git -C <folder> <args>`, its stdout captured; stderr dropped when quiet, else the terminal's."""
    result = subprocess.run(['git', '-C', folder, *args], stdout=subprocess.PIPE, text=True,
                            stderr=subprocess.DEVNULL if quiet else None)
    if check and result.returncode != 0:
        raise GitFailed(result.returncode)
    return result


def output(result: subprocess.CompletedProcess) -> str:
    """The output as `$(...)` gives it: the trailing newlines removed."""
    return result.stdout.rstrip('\n')


def tilde(path: str, home: str) -> str:
    """`${path/#$HOME/\\~}`: the home folder at the start written ~."""
    return '~' + path[len(home):] if home and path.startswith(home) else path


@dataclass
class Repository:
    """One repository's state: not_repository, else its branch, what is wrong (state) and the changed files."""
    label: str
    folder: str
    not_repository: bool = False
    branch: str = ''
    state: list[str] = field(default_factory=list)
    changes: list[str] = field(default_factory=list)

    @property
    def dirty(self) -> bool:
        return self.not_repository or bool(self.state)

    def lines(self, home: str, short: bool) -> list[str]:
        if self.not_repository:
            return [f'{self.label:<14} not a git repository (git init -b main {tilde(self.folder, home)})']
        if not self.state:
            return [f'{self.label:<14} {self.branch}: clean']
        shown = [] if short else [INDENT + line for line in self.changes[:FILES_SHOWN]]
        return [f'{self.label:<14} {self.branch}: {"; ".join(self.state)}', *shown]


def repository(label: str, folder: str) -> Repository:
    """The state of the repository at folder, which must be the top of its own repository."""
    found = Repository(label, folder)
    if git(folder, 'rev-parse', '--git-dir').returncode != 0 or \
            output(git(folder, 'rev-parse', '--show-toplevel', quiet=False)) != os.path.realpath(folder):
        found.not_repository = True
        return found
    branch = git(folder, 'symbolic-ref', '--short', '-q', 'HEAD')
    found.branch = output(branch) if branch.returncode == 0 else '(detached)'
    changes = output(git(folder, 'status', '--porcelain', check=True, quiet=False))
    if changes:
        found.changes = changes.split('\n')
        untracked = sum(1 for line in found.changes if line.startswith('??'))
        found.state.append(f'{len(found.changes) - untracked} changed, {untracked} not tracked')
    if git(folder, 'rev-parse', '-q', '--verify', 'HEAD').returncode != 0:
        found.state.append('no commit yet')
    elif not output(git(folder, 'remote', quiet=False)):
        found.state.append('no remote')
    else:
        upstream = git(folder, 'rev-parse', '--abbrev-ref', '-q', '@{upstream}')
        if upstream.returncode == 0:
            name = output(upstream)
            ahead = int(output(git(folder, 'rev-list', '--count', f'{name}..HEAD', check=True, quiet=False)) or 0)
            if ahead:
                found.state.append(f'{ahead} not pushed to {name}')
        else:
            found.state.append(f'no upstream for {found.branch}')
    return found


@dataclass
class Missing:
    """A workspace the instance lists that is not where it says."""
    label: str
    path: str
    instance: str
    dirty = True

    def lines(self, home: str, short: bool) -> list[str]:
        return [f'{self.label:<14} missing at {self.path} (ws -C {self.instance} bootstrap clones it)']


@dataclass
class Unlisted:
    """A workspace found under the instance that it does not list: its repository, then how to list it."""
    found: Repository
    instance_root: str
    relative: str

    @property
    def dirty(self) -> bool:
        return self.found.dirty

    def lines(self, home: str, short: bool) -> list[str]:
        return [*self.found.lines(home, short),
                f'{NOTE}not listed in the instance: git config -f {tilde(self.instance_root, home)}/.ws/config '
                f'workspace.{self.found.label}.path {self.relative}']


def under(context: Context, root: str) -> Context:
    """The context with home at root: the search finds the workspaces under it, as WS_HOME=<root> did."""
    return Context(home=Path(root), user_home=context.user_home, tool=context.tool, data=context.data,
                   state=context.state, global_config=context.global_config, environ=context.environ)


def report(context: Context, workspace: Workspace) -> Iterator[Repository | Missing | Unlisted]:
    """Each repository's entry, in the order printed: the workspace's own, then on the instance the listed ones
    (or Missing), then the ones under it it does not list (Unlisted)."""
    root = str(workspace.root)
    yield repository(workspace.name, root)
    if workspace.kind != 'instance':
        return
    listed: set[str] = set()
    for name, relative, _ in workspace.listed():
        if not name:
            continue
        path = f'{root}/{relative}'
        listed.add(os.path.realpath(path))
        if is_workspace(path):
            yield repository(name, path)
        else:
            yield Missing(name, relative, workspace.name)
    real = os.path.realpath(root)
    for other in Workspaces(under(context, root)).all():
        folder = str(other.root)
        if folder == real or folder in listed or not folder.startswith(real + '/'):
            continue
        yield Unlisted(repository(other.name, folder), root, folder[len(real) + 1:])


def main(context: Context, args: list[str]) -> int:
    short = False
    for arg in args:
        if arg in ('-h', '--help'):
            console.out(HELP)
            return 0
        if arg == '--short':
            short = True
        else:
            log.error("unknown argument '%s' (--short)", arg)
            return 2
    workspace = Workspaces(context).require('status')
    home = context.environ.get('HOME', '')
    dirty = False
    try:
        for entry in report(context, workspace):
            console.out(*entry.lines(home, short))
            dirty = dirty or entry.dirty
    except GitFailed as failed:
        return failed.code
    return 1 if dirty else 0
