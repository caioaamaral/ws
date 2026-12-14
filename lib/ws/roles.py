"""Roles, the lookup policy and templates: how each kind of document is placed in the workspaces.

A role (`[role "plan"]` in a `.ws/config`) says where a document goes and how it is made. The instance's
`~/ws/.ws/config` holds the roles and the lookup policy (`lookup.scope`, `lookup.order`); a workspace may add roles
or replace a role's keys, unless the role is `final`, and an isolated workspace reads nothing of the instance.
A role's template is the folder `templates/<role>/` of the workspace, of the instance or of the built-ins
(`~/.local/share/ws/templates`), in the order the policy gives. A role whose `made-by` names a command (`ws task new`)
has its documents made by that command only: it needs no template, and `ws document write` refuses it.
"""
from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from .config import ConfigFile
from .context import Context
from .workspace import Workspace, Workspaces

log = logging.getLogger('ws.roles')

NAME = re.compile(r'[a-z][a-z0-9-]*\Z')


def valid_name(name: str) -> bool:
    """A workspace, package or role name: lowercase letters, digits and dashes, starting with a letter."""
    return bool(NAME.match(name))


class Roles:
    """The roles as seen from one workspace (or from the instance alone, when workspace is None)."""

    def __init__(self, context: Context, workspace: Workspace | None = None):
        self.context = context
        self.workspace = workspace
        self.instance = ConfigFile(context.home / '.ws' / 'config')

    def _isolated(self) -> bool:
        return self.workspace is not None and self.workspace.isolated

    def _inner(self) -> ConfigFile | None:
        """The workspace's own config, unless the workspace is the instance itself."""
        if self.workspace is None:
            return None
        if os.path.realpath(self.workspace.root) == os.path.realpath(self.context.home):
            return None
        return self.workspace.config

    def lookup(self, key: str) -> str:
        """`scope` (document or session) or `order` (inner-first or instance-first), from the instance."""
        value = None if self._isolated() else self.instance.get(f'lookup.{key}')
        return value or {'scope': 'document', 'order': 'inner-first'}[key]

    def names(self) -> list[str]:
        """Every role either layer defines, the instance's first, each once."""
        files = [] if self._isolated() else [self.instance]
        inner = self._inner()
        if inner is not None:
            files.append(inner)
        seen: dict[str, None] = {}
        for config in files:
            for name, _ in config.get_regexp(r'^role\..*\.'):
                seen.setdefault(name.split('.', 1)[1].rsplit('.', 1)[0])
        return list(seen)

    def _instance_first(self, role: str) -> bool:
        return self.instance.get(f'role.{role}.final') == 'true' or self.lookup('order') == 'instance-first'

    def get(self, role: str, key: str) -> str:
        """A role's key: the workspace's, else the instance's; the instance's first for a final role or when
        `lookup.order` is instance-first."""
        inner_config = self._inner()
        inner = inner_config.get(f'role.{role}.{key}') if inner_config is not None else None
        outer = None if self._isolated() else self.instance.get(f'role.{role}.{key}')
        if outer and self._instance_first(role):
            return outer
        return inner or outer or ''

    def made_by(self, role: str) -> str:
        """The command that makes the role's documents (`made-by`), or '' when `ws document write` does."""
        return self.get(role, 'made-by').strip()

    def template_dirs(self, role: str) -> list[Path]:
        """The folders a role's template may be in, in the order they are tried."""
        inner = None
        if self._inner() is not None:
            inner = self.workspace.root / 'templates' / role
        outer = None if self._isolated() else self.context.home / 'templates' / role
        if outer is not None and self._instance_first(role):
            if self.instance.get(f'role.{role}.final') == 'true':
                inner = None
            dirs = [outer] + ([inner] if inner else [])
        else:
            dirs = ([inner] if inner else []) + ([outer] if outer else [])
        return dirs + [self.context.data / 'templates' / role]

    def template(self, role: str) -> Path | None:
        """The first of template_dirs that exists."""
        for folder in self.template_dirs(role):
            if folder.is_dir():
                return folder
        return None


def scope_root(context: Context, document: str) -> Workspace | None:
    """The workspace whose roles apply to a document: where it goes (scope document), or where the session started
    (scope session)."""
    workspaces = Workspaces(context)
    if Roles(context).lookup('scope') == 'session':
        resolved = workspaces.resolve()
        return resolved.workspace if resolved else None
    return workspaces.containing(document)


@dataclass
class Copied:
    """What copy_template did: the files and folders made (a folder's path ends with `/`), those left because they
    existed, and both in the order they were met (`entries`: ('create' or 'skip', path) each)."""
    created: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    entries: list[tuple[str, str]] = field(default_factory=list)

    def create(self, path: str) -> None:
        self.created.append(path)
        self.entries.append(('create', path))

    def skip(self, path: str) -> None:
        self.skipped.append(path)
        self.entries.append(('skip', path))


def copied_lines(copied: Copied, dry: bool) -> list[str]:
    """What `ws_copy_template` printed of a copy: a line per file or folder, then the count of files."""
    lines = [f'   create {path}' if action == 'create' else f'   skip   {path} (exists)'
             for action, path in copied.entries]
    files = sum(1 for path in copied.created if not path.endswith('/'))
    lines.append(f'   {files} file(s) {"to create" if dry else "created"}, {len(copied.skipped)} skipped')
    return lines


_FOR_KINDS = re.compile(r'(.*)@([a-z,-]+)\Z')
_BLOCK_OPEN = re.compile(r'\{\{#([a-z,-]+)\}\}\Z')
_BLOCK_CLOSE = re.compile(r'\{\{/[a-z,-]+\}\}\Z')


def _for_kind(text: str, kind: str) -> str:
    """Keep the lines of a template for one kind: `{{#a,b}}` ... `{{/a,b}}` blocks hold lines for those kinds only."""
    out: list[str] = []
    block: list[str] | None = None
    for line in re.findall(r'[^\n]*\n|[^\n]+\Z', text):  # awk's lines: split on \n only, a \r kept
        bare = line.rstrip('\n')
        opened = _BLOCK_OPEN.match(bare)
        if opened:
            block = opened.group(1).split(',')
            continue
        if _BLOCK_CLOSE.match(bare):
            block = None
            continue
        if block is None or kind in block:
            out.append(line)
    return ''.join(out)


def copy_template(template: Path, dest: Path, kind: str, name: str, dry: bool = False,
                  fill=lambda text: text, order=str) -> Copied:
    """Copy a template folder into dest for a kind: a file named `<path>@<kinds>` only for those kinds, a trailing
    `.template` dropped, `{{name}}` in a path replaced, kind blocks kept or dropped, `fill` applied to each file's
    text (the placeholders), which ends with a newline as awk and sed wrote it. A file that exists is left as it is.
    The files, then the folders, in the order `order` (a sort key, ws.lib.collate's) gives their full paths, as
    `find | sort` did."""
    copied = Copied()
    found = [path for path in template.rglob('*') if not path.is_symlink()]
    for source in sorted((path for path in found if path.is_file()), key=lambda path: order(str(path))):
        relative = source.relative_to(template).as_posix()
        for_kinds = _FOR_KINDS.match(relative)
        if for_kinds:
            if kind not in for_kinds.group(2).split(','):
                continue
            relative = for_kinds.group(1)
        relative = relative.removesuffix('.template').replace('{{name}}', name)
        destination = dest / relative
        if destination.exists():
            copied.skip(relative)
            continue
        copied.create(relative)
        if dry:
            continue
        destination.parent.mkdir(parents=True, exist_ok=True)
        # Bytes, as awk and sed handled them: CRLF and bytes that are not UTF-8 go through unchanged.
        text = fill(_for_kind(source.read_bytes().decode('utf-8', 'surrogateescape'), kind))
        if text and not text.endswith('\n'):
            text += '\n'
        destination.write_bytes(text.encode('utf-8', 'surrogateescape'))
        if os.access(source, os.X_OK):  # chmod +x: the x bits the umask lets through
            mask = os.umask(0)
            os.umask(mask)
            destination.chmod(destination.stat().st_mode | (0o111 & ~mask))
    # The template's folders, also those whose only file belongs to other kinds.
    for folder in sorted((path for path in found if path.is_dir()), key=lambda path: order(str(path))):
        relative = folder.relative_to(template).as_posix()
        if (dest / relative).exists():
            continue
        if not dry:
            (dest / relative).mkdir(parents=True, exist_ok=True)
        copied.create(relative + '/')
    return copied
