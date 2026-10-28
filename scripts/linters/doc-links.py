#!/usr/bin/env python3
"""Checks the links of every document of a workspace: the files a link points to, the anchors, and the documents that
are themselves links.

Usage: linters/doc-links.py [--quiet] [ROOT]    (default: $WS_ROOT, else $WS_ACTIVE)

The documents are every .md file below ROOT and every row of mdquill's document tables whose file is below ROOT. The
rows come from `mdquill ls ROOT --json`: the scopes its walk finds (ROOT's own `.ws/mdquill/`, the instance's unless a
scope's `[lookup] root` ends the walk below it, the user's own table) and those below ROOT. ROOT's scope and
the instance's, when mdquill does not read them (its `[lookup] dirs` lacks the name) or mdquill is missing, fails or
has no `ls`, are read here (`documents.tsv`). Left out: the workspaces nested in ROOT, which are checked on
their own, and the folders the ignore list names. A document that is a link is checked where it leads, once however
many links lead there, and only for leading somewhere when that place is outside ROOT, ignored or in a nested
workspace. In a folder of the symlinks-only list, only the links that lead nowhere are problems, whatever their
names (a whiteboard's link to an archived plan or report folder), not the links inside its documents (session notes,
whose links go stale as plans are archived).

Both lists are folder names, matched at any depth, or paths relative to ROOT with a `/` (`metrics/raw`, `./notes`);
each is the built-in one plus the values of ROOT's `.ws/config` and the instance's (unless isolated). The ignore list
also holds ROOT's `[source] path`, the clone of an upstream another team keeps.

  [lint "links"]
      ignore = drafts                 ; adds a folder to leave out
      symlinks-only = notes           ; adds a folder checked only for broken linked documents

A problem: a document that is a link to nothing, and in a document a link to a file that does not exist, an anchor
the target does not have, or a reference with no definition, as lint-markdown checks them (a folder's
.lint-markdown exemptions count); and a document that cannot be read (a trackable file with neither mdtrailer nor
mdtrack installed). Exits 1 if anything is wrong.
"""

import argparse
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

IGNORE = ['.git', 'src', 'packages', 'scratchpads', 'archived', 'templates', 'metrics/raw', 'build', 'install', 'log',
          'node_modules', 'out', 'results', 'sandbox', 'worktrees', '.venv', '__pycache__', '.cache', 'autoproj',
          '.autoproj']
SYMLINKS_ONLY = ['whiteboards']
SCOPE_DIRS = ['.ws/mdquill', '.mdquill']
LINK_PROBLEMS = ('missing file:', 'missing anchor:', 'undefined reference:')


def load_markdown():
    spec = importlib.util.spec_from_file_location('markdown_lint', Path(__file__).resolve().parent / 'markdown.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def config_values(config, key):
    if not config.is_file():
        return []
    result = subprocess.run(['git', 'config', '-f', str(config), '--get-all', key], capture_output=True, text=True)
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def config_bool(config, key):
    if not config.is_file():
        return False
    result = subprocess.run(['git', 'config', '-f', str(config), '--type=bool', '--get', key],
                            capture_output=True, text=True)
    return result.stdout.strip() == 'true'


class Folders:
    """A list of folders: names match at any depth, paths with a `/` from ROOT."""

    def __init__(self, entries):
        self.names = {os.path.normpath(e).strip('/') for e in entries if '/' not in e}
        self.paths = {os.path.normpath(e).strip('/') for e in entries if '/' in e}

    def match(self, relative):
        parts = Path(relative).parts
        return any(p in self.names for p in parts) or \
            any(relative == p or relative.startswith(p + '/') for p in self.paths)


def instance_of(root, home):
    """The instance's folder if ROOT is a workspace in it, read by ROOT; else None."""
    if root == home or not (home / '.ws' / 'config').is_file():
        return None
    if home not in root.parents or config_bool(root / '.ws' / 'config', 'workspace.isolated'):
        return None
    return home


def scope_folders(root, instance):
    """The scope folders ROOT reads, its own first, each that exists."""
    return [base / name for base in [root] + ([instance] if instance else []) for name in SCOPE_DIRS
            if (base / name).is_dir()]


def mdquill_rows(root):
    """(paths, scopes) of the rows below ROOT from `mdquill ls --json`, and the scopes mdquill read them from; None
    when mdquill cannot list them."""
    tool = shutil.which('mdquill')
    if not tool:
        return None
    result = subprocess.run([tool, 'ls', str(root), '--json'], capture_output=True, text=True)
    if result.returncode != 0:
        said = (result.stderr.strip().splitlines() or [''])[-1]
        print(f'doc-links: mdquill ls fails (exit {result.returncode}{": " + said if said else ""}): reading the tables',
              file=sys.stderr)
        return None
    try:
        listed = json.loads(result.stdout)
    except json.JSONDecodeError:
        listed = None
    if not isinstance(listed, list):
        print('doc-links: mdquill ls prints no JSON list: reading the tables', file=sys.stderr)
        return None
    if not all(isinstance(row, dict) and all(isinstance(row.get(k), str) and os.path.isabs(row[k])
                                             for k in ('path', 'scope')) for row in listed):
        print('doc-links: mdquill ls gives rows of an unknown shape: reading the tables', file=sys.stderr)
        return None
    paths = [p for p in (resolved_row(row['path']) for row in listed) if below(root, p)]
    return paths, {Path(os.path.realpath(row['scope'])) for row in listed}


def resolved_row(path):
    """A row's path with its folder resolved, as ROOT is: a document that is a link keeps its own name."""
    path = Path(os.path.normpath(path))
    return Path(os.path.realpath(path.parent)) / path.name


def below(root, path):
    return root == path or root in path.parents


def table_rows(scope, root):
    """The paths of the rows of a scope's table that lie below ROOT, read without mdquill."""
    table = scope / 'documents.tsv'
    if table.is_file():
        scope_root = scope.parent if scope.name == '.mdquill' else scope.parent.parent   # a row's path is from here
        for line in table.read_text(errors='ignore').splitlines():
            fields = line.split('\t')
            if line.startswith('#') or len(fields) < 5:
                continue
            path = resolved_row(scope_root / os.path.expanduser(fields[4]))
            if below(root, path):
                yield path


def in_nested(root, path):
    """True if path lies in a workspace nested in ROOT."""
    return any((p / '.ws' / 'config').is_file() for p in [path, *path.parents] if root in p.parents)


def documents(root, ignore, symlinks_only, rows):
    """(path, symlinks-only) for each document below ROOT, nested workspaces and ignored folders left out."""
    found = {}
    for folder, dirs, files in os.walk(root):
        here = Path(folder)
        relative = here.relative_to(root).as_posix()
        kept = []
        for d in sorted(dirs):
            path = here / d
            rel = path.relative_to(root).as_posix()
            if ignore.match(rel) or (path / '.ws' / 'config').is_file():
                continue
            if path.is_symlink():   # a linked folder: its documents belong where it points
                continue
            kept.append(d)
        dirs[:] = kept
        only_links = symlinks_only.match(relative)
        for name in sorted(files):   # a link that leads nowhere is in files, whatever it was meant to be
            path = here / name
            if name.endswith('.md') or only_links and path.is_symlink() and not path.exists():
                found[path] = only_links
    for path in rows:
        rel = path.relative_to(root).as_posix()
        if path in found or ignore.match(rel) or in_nested(root, path):
            continue
        if path.exists() or path.is_symlink():
            found[path] = symlinks_only.match(Path(rel).parent.as_posix())
    return found


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('root', nargs='?', default=os.environ.get('WS_ROOT') or os.environ.get('WS_ACTIVE'))
    parser.add_argument('--quiet', action='store_true', help='print only problems and the summary')
    args = parser.parse_args()
    if not args.root:
        sys.exit('doc-links: no workspace: give ROOT, or run it through ws (WS_ROOT)')
    root = Path(args.root).resolve()
    home = Path(os.environ.get('WS_HOME', Path.home() / 'ws')).resolve()
    instance = instance_of(root, home)
    configs = [root / '.ws' / 'config'] + ([instance / '.ws' / 'config'] if instance else [])
    upstream = [v.strip('/') + '/' for v in config_values(root / '.ws' / 'config', 'source.path')]  # another team's
    ignore = Folders(IGNORE + upstream + [v for c in configs for v in config_values(c, 'lint.links.ignore')])
    symlinks_only = Folders(SYMLINKS_ONLY + [v for c in configs for v in config_values(c, 'lint.links.symlinks-only')])
    scopes = scope_folders(root, instance)
    listed = mdquill_rows(root)
    rows, read = listed if listed else ([], set())
    for scope in scopes:   # a scope mdquill does not read (its [lookup] dirs lacks the name): its table, read here
        unread = [] if scope.resolve() in read else list(table_rows(scope, root))
        if unread and listed:
            print(f'doc-links: mdquill ls does not read {scope}: reading its table', file=sys.stderr)
        rows += unread

    markdown = load_markdown()
    total = checked = 0
    seen = set()
    found = documents(root, ignore, symlinks_only, rows)
    for path in sorted(found, key=lambda p: (p.is_symlink(), p)):   # a document by its own name before a link to it
        only_links = found[path]
        shown = path.relative_to(root).as_posix()
        if path.is_symlink() and not path.exists():
            print(f'{shown}: a link to nothing: {os.readlink(path)}')
            total += 1
            continue
        if only_links:
            continue
        resolved = path.resolve()
        if path.is_symlink() and (root not in resolved.parents or ignore.match(resolved.relative_to(root).as_posix())
                                  or in_nested(root, resolved)):
            continue   # it leads somewhere; what is there is checked where it lives, if anywhere
        if resolved in seen or not resolved.is_file():   # a second link to a document, or a row naming a folder
            continue
        seen.add(resolved)
        if markdown.exemption(resolved) is not None:   # skip, or no-links: nothing of a links check is left
            continue
        checked += 1
        try:
            markdown.read_document(resolved)
        except markdown.Unreadable as error:
            print(f'{shown}: cannot read: {error}')
            total += 1
            continue
        for number, message in sorted(markdown.check_file(resolved, False)):
            if message.startswith(LINK_PROBLEMS):
                print(f'{shown}:{number}: {message}')
                total += 1
    print(f'doc-links: {checked} document(s) checked in {root}, {total} problem(s)')
    return 1 if total else 0


if __name__ == '__main__':
    sys.exit(main())
