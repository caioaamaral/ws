"""ws manifest: choose the packages of the workspace (.ws/manifest); packages/ follows it.

Usage: ws manifest list | available | add <name>... | remove <name>... | edit | sync [--check]
.ws/manifest (git config format, one [package "<name>"] section with path = src/<path>) is the selection; packages/
holds relative symlinks generated from it (packages/<name> -> ../src/<path>), like env.sh. add, remove and edit
change the manifest, then sync; sync makes packages/ match it (links added, removed, broken ones reported);
sync --check changes nothing and exits 1 when packages/ is out of date. A package is a folder under src/ with a
package.xml (autoproj), or a .uproject or .uplugin (unreal-dev, plugins in src/<Project>/Plugins/<Plugin>); in a
workspace of kind packages, also every folder directly under src/. packages/ gets a COLCON_IGNORE, except in kind
packages. Acts on the active workspace, or -C <workspace>.
"""
from __future__ import annotations

import fnmatch
import os
import subprocess
import sys
from pathlib import Path

from .. import console
from ..config import ConfigFile
from ..context import Context
from ..lib import collate
from ..workspace import Workspace, Workspaces

HELP = __doc__.split('\n', 2)[2].rstrip('\n')
ACTIONS = ('list', 'available', 'add', 'remove', 'edit', 'sync')

# Folders the search for packages does not enter: build output and content of Unreal projects, node's modules.
PRUNED = ('.git', 'Intermediate', 'Binaries', 'Saved', 'DerivedDataCache', 'Content', 'node_modules')
MARKERS = ('package.xml', '*.uproject', '*.uplugin')
DEPTH = 4


class NoPackage(Exception):
    """A name `add` found no package for; `lines` holds what the sync after it printed all the same."""

    def __init__(self, name: str, lines: list[str]):
        super().__init__(f"no package '{name}' under src/")
        self.lines = lines


class Manifest:
    """A workspace's .ws/manifest and its packages/."""

    def __init__(self, context: Context, workspace: Workspace):
        self.context = context
        self.root = workspace.root
        self.kind = workspace.kind
        self.path = self.root / '.ws' / 'manifest'
        self.packages = self.root / 'packages'
        self.src = self.root / 'src'
        self.order = collate.key(context.environ)

    # --- reading -----------------------------------------------------------------------------------------------------

    def available(self) -> list[tuple[str, str]]:
        """(name, path relative to src/) of each package found, sorted as `sort -u` sorted the folders."""
        src = str(self.src)
        if not os.path.isdir(src):
            return []
        folders: set[str] = set()

        def walk(folder: str, depth: int) -> None:
            try:
                names = os.listdir(folder)
            except OSError:
                return
            for name in names:
                path = os.path.join(folder, name)
                if name in PRUNED:
                    continue
                if any(fnmatch.fnmatchcase(name, marker) for marker in MARKERS):
                    folders.add(folder)
                if depth < DEPTH and os.path.isdir(path) and not os.path.islink(path):
                    walk(path, depth + 1)
        walk(src, 1)
        if self.kind == 'packages':
            for name in os.listdir(src):
                path = os.path.join(src, name)
                if not name.startswith('.') and os.path.isdir(path) and not os.path.islink(path):
                    folders.add(path)
        found = []
        for folder in sorted(folders, key=self.order):
            relative = folder[len(src) + 1:] if folder.startswith(src + '/') else folder
            found.append((os.path.basename(folder), relative))
        return found

    def config(self) -> ConfigFile:
        return ConfigFile(self.path)

    def entries(self) -> list[tuple[str, str]]:
        """(name, path relative to the root) of each package of the manifest, in its order."""
        if not self.path.is_file():
            return []
        found = []
        for key, value in self.config().get_regexp(r'^package\..*\.path$'):
            found.append((key[len('package.'):-len('.path')], value or ''))
        return found

    def has(self, name: str) -> bool:
        return self.path.is_file() and bool(self.config().get_all(f'package.{name}.path'))

    def _links(self, pattern_dot: bool) -> list[Path]:
        """packages/* (pattern_dot False) or packages/.[!.]* (True), sorted as the shell's glob."""
        try:
            names = os.listdir(self.packages)
        except OSError:
            return []
        if pattern_dot:
            names = [name for name in names if name.startswith('.') and len(name) > 1 and name[1] != '.']
        else:
            names = [name for name in names if not name.startswith('.')]
        return [self.packages / name for name in sorted(names, key=self.order)]

    # --- writing -----------------------------------------------------------------------------------------------------

    def seed(self) -> list[str]:
        """The links were the selection before .ws/manifest: a workspace without one gets it from them."""
        if self.path.is_file() or not self.packages.is_dir():
            return []
        seeded = 0
        for link in self._links(False):
            if not link.is_symlink():
                continue
            target = os.readlink(link)
            if not target.startswith('../src/'):
                continue
            self.config().set(f'package.{link.name}.path', target[len('../'):])
            seeded += 1
        return [f'ws manifest: .ws/manifest made from the {seeded} link(s) of packages/'] if seeded else []

    def sync(self, check: bool = False) -> tuple[list[str], int]:
        """Make packages/ match the manifest: (the lines printed, the changes made or, with check, to make)."""
        lines: list[str] = []
        changes = 0
        colcon = self.packages / 'COLCON_IGNORE'
        if not check:
            self.packages.mkdir(parents=True, exist_ok=True)
            # colcon must not find a package twice (no colcon in kind packages)
            if self.kind != 'packages' and not colcon.exists():
                colcon.write_text('')
        elif self.kind != 'packages' and not colcon.exists():
            lines.append('  ! packages/COLCON_IGNORE is missing')
            changes += 1
        wanted: set[str] = set()
        for name, path in self.entries():
            if not name:
                continue
            wanted.add(name)
            want = f'../{path}'
            link = self.packages / name
            if not (self.root / path).exists():
                lines.append(f'  ! {name}: {path} does not exist (broken)')
            if link.is_symlink() and os.readlink(link) == want:
                continue
            if link.exists() and not link.is_symlink():
                lines.append(f'  ! {name}: packages/{name} is not a link; left alone')
                changes += 1
                continue
            changes += 1
            if not check:
                if link.is_symlink():
                    link.unlink()
                os.symlink(want, link)
            lines.append(f'  + {name} -> {want}')
        if self.packages.is_dir():
            for link in self._links(False) + self._links(True):
                if not link.is_symlink() or link.name in wanted:
                    continue
                changes += 1
                if not check:
                    link.unlink()
                lines.append(f'  - {link.name}')
        if check and changes:
            lines.append(f'ws manifest: packages/ is out of date ({changes} change(s)); run: ws manifest sync')
        return lines, changes

    def add(self, names: list[str]) -> tuple[list[str], list[str]]:
        """Add packages by name: (the lines printed, the names not found)."""
        lines = self.seed()
        table = self.available()
        missing = []
        for name in names:
            path = next((path for found, path in table if found == name), None)
            if path is None:
                missing.append(name)
                continue
            self.config().set(f'package.{name}.path', f'src/{path}')
        lines += self.sync()[0]
        return lines, missing

    def remove(self, names: list[str]) -> tuple[list[str], list[str]]:
        """Remove packages by name: (the lines printed, the names the manifest does not hold)."""
        lines = self.seed()
        missing = []
        for name in names:
            if self.has(name):
                self.config().remove_section(f'package.{name}')
            else:
                missing.append(name)
        lines += self.sync()[0]
        return lines, missing


def padded(name: str) -> str:
    """`printf %-36s`: padded to 36 bytes, not characters."""
    return name + ' ' * (36 - len(name.encode('utf-8', 'surrogateescape')))


def add(context: Context, workspace: Workspace, name: str) -> list[str]:
    """What `ws manifest add <name>` prints on stdout; NoPackage (holding those lines) when src/ has no such
    package."""
    lines, missing = Manifest(context, workspace).add([name])
    if missing:
        raise NoPackage(name, lines)
    return lines


def main(context: Context, args: list[str]) -> int:
    try:
        return run(context, args)
    except OSError as error:  # packages/ a file...: one line, as bash's mkdir said it, not a traceback
        print(f'ws manifest: {error.filename}: {error.strerror}', file=sys.stderr)
        return 1


def run(context: Context, args: list[str]) -> int:
    first = args[0] if args else ''
    if first in ('-h', '--help'):
        console.out(HELP, '')  # the bash usage took a blank line with it
        return 0
    if first not in ACTIONS and first != '':
        print(f"ws manifest: unknown command '{first}' (list, available, add, remove, edit, sync)", file=sys.stderr)
        return 2
    manifest = Manifest(context, Workspaces(context).require('manifest'))
    action, rest = (first or 'list'), args[1:]
    if action == 'list':
        console.out(*manifest.seed())
        if not manifest.path.is_file():
            console.out('ws manifest: no packages yet (add some: ws manifest add <name>)')
            return 0
        for name, path in manifest.entries():
            if not name:
                continue
            state = ''
            if not (manifest.root / path).exists():
                state = '  (missing)'
            if not state and not (manifest.packages / name).is_symlink():
                state = '  (not linked: ws manifest sync)'
            console.out(f'  {padded(name)} {path}{state}')
        return 0
    if action == 'available':
        console.out(*manifest.seed())
        for name, path in manifest.available():
            mark = '*' if manifest.has(name) else ' '
            console.out(f'{mark} {padded(name)} src/{path}')
        return 0
    if action in ('add', 'remove'):
        if not rest:
            usage = ('usage: ws manifest add <name>... (see: ws manifest available)' if action == 'add'
                     else 'usage: ws manifest remove <name>...')
            print(usage, file=sys.stderr)
            return 2
        lines, missing = (manifest.add if action == 'add' else manifest.remove)(rest)
        for name in missing:
            print(f"ws manifest: no package '{name}' under src/" if action == 'add'
                  else f"ws manifest: '{name}' is not in the manifest", file=sys.stderr)
        console.out(*lines)
        return 1 if missing else 0
    if action == 'edit':
        console.out(*manifest.seed())
        manifest.path.parent.mkdir(parents=True, exist_ok=True)
        if not manifest.path.is_file():
            manifest.path.write_text('')
        sys.stdout.flush()
        done = subprocess.run(['git', 'config', '-f', str(manifest.path), '--edit'], env=context.environ)
        if done.returncode:
            return done.returncode
        console.out(*manifest.sync()[0])
        return 0
    # sync
    console.out(*manifest.seed())
    check = rest[:1] == ['--check']
    lines, changes = manifest.sync(check)
    console.out(*lines)
    return 1 if check and changes else 0
