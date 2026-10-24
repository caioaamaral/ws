"""Placing a new document as its role says.

A role (`[role "<name>"]`, read through `ws.roles`) gives the path, with `<package>`, `<name>`, `<number>` (the next
free one, counting the same folder under archived/) and `<branch>` filled in, the kind, the shape (one file, or a folder
copied from the role's template) and whether its document is trackable. Each file whose frontmatter names a kind is
written by `mdquill write` (`MDQUILL_VIA=ws document write`), the role's own kind replaced by `--kind`, which must
extend it; the others are copied, `{{name}}` filled in. Each file mdquill writes gets its row in the workspace's table
of documents (`ws.documents.table`), and keeps it through `mdtrack init`, which makes a trackable file
`<name>.trailer.md`. `plan` checks every kind before anything is made; `apply` makes the files and returns mdquill's
guidelines for the kinds written.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

from . import INSTALL, DocumentError, table
from .markdown import SUFFIX
from ..context import Context
from ..roles import Roles
from ..workspace import Workspace

VIA = 'ws document write'
FRONT_KIND = re.compile(r'\A---\n(?:.*\n)*?kind:\s*(\S+)\s*\n(?:.*\n)*?---\n')
HEADING = re.compile(r'^#\s+(.+)$', re.M)
COPIED_AS_TEXT = ('.md', '.sh', '.txt', '')


class Mdquill:
    """mdquill as one workspace sees it: run in a folder, with the scopes of the lookup policy, the workspace's rows
    in its own table."""

    def __init__(self, context: Context, workspace: Workspace, roles: Roles):
        self.environ = dict(context.environ, MDQUILL_VIA=VIA)
        self.table = table.scope(workspace.root)
        self.scopes = self.scopes_for(context, workspace, roles)

    @staticmethod
    def scopes_for(context: Context, workspace: Workspace, roles: Roles) -> list[Path] | None:
        """None to let mdquill walk up from the document (inner-first, the instance read: the walk finds the
        workspace's .ws/mdquill, then the instance's); else the scopes in the lookup order, each that exists, and the
        workspace's own, which `apply` makes before its first row."""
        isolated = workspace.isolated
        order = roles.lookup('order')
        if order == 'inner-first' and not isolated:
            return None
        inner, outer = table.scope(workspace.root), table.scope(context.home)
        found = [inner] if isolated else [outer, inner] if order == 'instance-first' else [inner, outer]
        return [scope for scope in found if scope == inner or scope.is_dir()]

    def run(self, args: list[str], cwd: Path) -> subprocess.CompletedProcess:
        extra = ['--scopes', ':'.join(map(str, self.scopes))] if self.scopes is not None else []
        return subprocess.run(['mdquill', *args, *extra], capture_output=True, text=True, cwd=str(cwd),
                              env=self.environ)

    def known(self, kind: str, cwd: Path) -> dict | None:
        """The kind as mdquill resolves it (`mdquill kinds <kind> --json`), or None when mdquill has no such kind."""
        out = self.run(['kinds', kind, '--json'], cwd)
        if out.returncode:
            return None
        try:
            return json.loads(out.stdout)
        except ValueError:
            raise DocumentError(f'mdquill kinds {kind} --json: not JSON; mdquill is older than ws needs, update it')

    def extends(self, variant: str, base: str, cwd: Path) -> bool:
        """True when variant is base, or extends it somewhere along its chain (mdquill's `extends`, nearest first)."""
        return variant == base or base in ((self.known(variant, cwd) or {}).get('extends') or [])

    def kinds(self, cwd: Path) -> list[str]:
        lines = self.run(['kinds'], cwd).stdout.split('\n')[1:]
        return [line.split()[0] for line in lines if line.strip()]


def fill(pattern: str, values: dict[str, str]) -> str:
    for key, value in values.items():
        pattern = pattern.replace(f'<{key}>', value).replace(f'{{{{{key}}}}}', value)
    return pattern


def next_number(folder: Path, root: Path | None = None) -> str:
    """The number after the highest in folder and, given the workspace's root, in the same folder under archived/,
    where done documents keep their numbers."""
    folders = [folder]
    if root is not None and folder.is_relative_to(root) and not folder.is_relative_to(root / 'archived'):
        folders.append(root / 'archived' / folder.relative_to(root))
    numbers = [int(m.group(1)) for each in folders for path in (each.iterdir() if each.is_dir() else ())
               for m in [re.match(r'(\d{4})-', path.name)] if m]
    return f'{max(numbers, default=0) + 1:04d}'


def existing_parent(path: Path) -> Path:
    while not path.exists():
        path = path.parent
    return path


class Item:
    """One file to make: its path relative to the destination ('' for a file role), the kind mdquill writes it as
    (None: copied from source), whether it is trackable, and its title."""

    __slots__ = ('rel', 'kind', 'trailer', 'source', 'title')

    def __init__(self, rel: str, kind: str | None, trailer: bool, source: Path | None, title: str | None):
        self.rel, self.kind, self.trailer, self.source, self.title = rel, kind, trailer, source, title


class Written:
    """A document planned: where it goes, the values its placeholders take, and the files to make."""

    __slots__ = ('dest', 'values', 'items', 'mdquill')

    def __init__(self, dest: Path, values: dict[str, str], items: list[Item], mdquill: Mdquill):
        self.dest, self.values, self.items, self.mdquill = dest, values, items, mdquill

    def path(self, item: Item) -> Path:
        return self.dest / item.rel if item.rel else self.dest

    def final(self, item: Item) -> Path:
        """Where the item ends: a trackable file's .md becomes .trailer.md at `mdtrack init`."""
        if not item.trailer:
            return self.path(item)
        path = self.path(item)
        return path.with_name(path.name[:-3] + SUFFIX)


def plan(context: Context, workspace: Workspace, role: str, name: str, kind: str | None = None,
         package: str | None = None, branch: str | None = None, title: str | None = None) -> Written:
    roles = Roles(context, workspace)
    names = roles.names()
    if role not in names:
        raise DocumentError(f'no role {role!r} (the roles here: {", ".join(names) or "none"}; they are set in '
                            '.ws/config)')
    pattern, role_kind = roles.get(role, 'path'), roles.get(role, 'kind')
    shape, track = roles.get(role, 'shape') or 'file', roles.get(role, 'track') == 'true'
    if not pattern or not role_kind:
        raise DocumentError(f'role {role!r}: path and kind must be set')
    for tool in ['mdquill'] + (['mdtrack'] if track else []):
        if not shutil.which(tool, path=context.environ.get('PATH')):
            raise DocumentError(f'{tool} is not installed: {INSTALL.get(tool, f"install {tool}")}')

    values = {'name': name, 'branch': branch or name}
    if '<package>' in pattern:
        if not package:
            raise DocumentError(f'role {role!r} places documents under <package>: give --package <name>')
        values['package'] = package
    root = workspace.root
    if '<number>' in pattern:
        values['number'] = next_number((root / fill(pattern, dict(values, number='0000')).rstrip('/')).parent, root)
    dest = root / fill(pattern, values).rstrip('/')
    if dest.exists() or (dest.suffix == '.md' and dest.with_name(dest.name[:-3] + SUFFIX).exists()):
        raise DocumentError(f'{dest}: already exists')
    title = title or name.replace('-', ' ')
    doc_kind_default = kind or role_kind
    mdquill = Mdquill(context, workspace, roles)
    if mdquill.scopes is None and not table.looked_for(context):
        raise DocumentError(f'mdquill does not look for {table.MDQUILL_DIR} folders, where each workspace keeps its '
                            f'table of documents ([lookup] dirs in {context.shown(table.user_config(context))}): '
                            'run ws bootstrap, which adds it')
    cwd = existing_parent(dest.parent)

    items = []
    if shape == 'folder':
        template = roles.template(role)
        if template is None:
            tried = ', '.join(str(folder) for folder in roles.template_dirs(role))
            raise DocumentError(f'role {role!r} is a folder, and no template {role}/ is found ({tried})')
        for source in sorted(template.rglob('*')):
            if not source.is_file():
                continue
            rel = fill(str(source.relative_to(template)), values)
            text = source.read_text(errors='ignore') if source.suffix == '.md' else ''
            found = FRONT_KIND.match(text)
            if found:
                doc_kind = doc_kind_default if found.group(1) == role_kind else found.group(1)
                heading = HEADING.search(text)
                doc_title = fill(heading.group(1), {'name': title}) if heading else title
                trailer = rel.endswith(SUFFIX)
                rel = rel[:-len(SUFFIX)] + '.md' if trailer else rel
                items.append(Item(rel, doc_kind, trailer, None, doc_title))
            else:
                items.append(Item(rel, None, False, source, None))
    else:
        if dest.suffix != '.md':
            raise DocumentError(f"role {role!r}: a file role's path ends in .md ({pattern})")
        items.append(Item('', doc_kind_default, track, None, title))

    # Every kind known, a variant extending the role's kind, before anything is made.
    if kind and kind != role_kind and not mdquill.extends(kind, role_kind, cwd):
        raise DocumentError(f'kind {kind!r} does not extend {role_kind!r}, the kind of role {role!r}')
    for item in items:
        found = mdquill.known(item.kind, cwd) if item.kind else {}
        if found is None:
            have = ', '.join(mdquill.kinds(cwd)) or 'none'
            raise DocumentError(f'mdquill has no kind {item.kind!r} here (it has: {have}); add it to a scope, such '
                                f'as {root / ".ws" / "mdquill" / "kinds" / item.kind}/')
        if found.get('enabled') is False:
            raise DocumentError(f'the kind {item.kind!r} is turned off here (mdquill kinds {item.kind} on turns it '
                                'back on)')
    return Written(dest, values, items, mdquill)


def apply(written: Written, shown=str) -> list[str]:
    """Make every file; returns mdquill's guidelines for the kinds written, once each."""
    voices = []
    if any(item.kind for item in written.items):
        written.mdquill.table.mkdir(parents=True, exist_ok=True)
    for item in written.items:
        path = written.path(item)
        path.parent.mkdir(parents=True, exist_ok=True)
        if item.source:
            if item.source.suffix in COPIED_AS_TEXT or item.source.name.startswith('.'):
                path.write_text(fill(item.source.read_text(errors='ignore'), written.values))
                shutil.copymode(item.source, path)
            else:
                shutil.copy2(item.source, path)
            continue
        out = written.mdquill.run(['write', item.kind, str(path), item.title, '--scope', str(written.mdquill.table)],
                                  existing_parent(path.parent))
        if table.older(out):
            raise DocumentError(table.OLDER)
        if out.returncode:
            raise DocumentError(f'mdquill write {item.kind} {shown(path)}: {out.stderr.strip() or out.stdout.strip()}')
        voices.append('\n'.join(line for line in out.stdout.strip().split('\n') if not line.startswith('wrote ')).strip())
        if item.trailer:
            init = subprocess.run(['mdtrack', 'init', str(path)], capture_output=True, text=True)
            if init.returncode:
                raise DocumentError(f'mdtrack init {shown(path)}: {init.stderr.strip()}')
            final = written.final(item)
            out = written.mdquill.run(['retrack', str(path), str(final)], final.parent)
            if out.returncode:
                raise DocumentError(f'mdquill retrack {shown(path)} {shown(final)}: {out.stderr.strip()}')
    return list(dict.fromkeys(voice for voice in voices if voice))
