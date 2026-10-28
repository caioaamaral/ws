"""Which workspace a command is about: what a workspace is, the instance, the search, and the choice of one.

A workspace is a folder holding `.ws/config`. The search finds them through globs (`ws.search` in the global config,
else `<home>/`, `<home>/*/` and `<home>/*/*/`); `resolve` picks the one a command acts on: `-C`, else `$WS_TARGET`,
else `$WS_ACTIVE`, else `$CLAUDE_PROJECT_DIR` when it holds `.ws/config`. Nothing is guessed from the current folder.
"""
from __future__ import annotations

import glob
import os
from pathlib import Path

from .config import ConfigFile
from .context import Context


class NoWorkspace(Exception):
    """No workspace where one was needed; the message is the one line the CLI prints."""


def is_workspace(folder: str | os.PathLike) -> bool:
    return os.path.isfile(os.path.join(folder, '.ws', 'config'))


def looks_like_path(text: str) -> bool:
    """A name with a slash, `.`, `..` or a leading ~ names a folder, not a workspace."""
    return '/' in text or text in ('.', '..') or text.startswith('~')


class Workspace:
    """A workspace by the real path of the folder holding its .ws/config; its config read on first use."""

    __slots__ = ('root', '_config')

    def __init__(self, root: Path):
        self.root = root
        self._config: ConfigFile | None = None

    def __eq__(self, other) -> bool:
        return isinstance(other, Workspace) and other.root == self.root

    def __hash__(self) -> int:
        return hash(self.root)

    def __repr__(self) -> str:
        return f'Workspace({str(self.root)!r})'

    @property
    def config(self) -> ConfigFile:
        """Read for the search: a config that cannot be read or parsed reads as empty, with a warning, so one broken
        workspace does not hide the others; writing to it raises the reason (`ConfigFile` with strict=False)."""
        if self._config is None:
            self._config = ConfigFile(self.root / '.ws' / 'config', strict=False)
            if self._config.error is not None:
                import logging  # here only: the hooks' start time pays for no logging
                logging.getLogger('ws.workspace').warning('%s (read as empty)', self._config.error)
        return self._config

    def get(self, name: str, default: str | None = None) -> str | None:
        return self.config.get(name, default)

    @property
    def name(self) -> str:
        return self.config.get('workspace.name') or ''

    @property
    def kind(self) -> str:
        return self.config.get('workspace.kind') or ''

    @property
    def group(self) -> str:
        return self.config.get('workspace.group') or ''

    @property
    def isolated(self) -> bool:
        """True when the workspace reads nothing of the instance: `workspace.isolated = true`, literally, as
        `common.sh` reads it for the commands still in bash."""
        values = self.config.get_all('workspace.isolated')
        return bool(values) and values[-1] == 'true'  # a bare `isolated` is git's true, but common.sh's empty

    @property
    def is_instance(self) -> bool:
        return self.kind == 'instance'

    def listed(self) -> list[tuple[str, str, str]]:
        """An instance's `[workspace "<name>"]` sections: (name, path, url) each, in order."""
        return [(name, self.get(f'workspace.{name}.path') or '', self.get(f'workspace.{name}.url') or '')
                for name in self.config.subsections('workspace') if self.get(f'workspace.{name}.path')]


class Resolved:
    """The workspace a command acts on, and why: target (-C), ws-target, ws-active or claude-project-dir."""

    __slots__ = ('workspace', 'source')

    def __init__(self, workspace: Workspace, source: str):
        self.workspace, self.source = workspace, source


def _real(path: str | os.PathLike) -> Path:
    return Path(os.path.realpath(path))


class Workspaces:
    """The search, made from a Context."""

    def __init__(self, context: Context):
        self.context = context

    def search_globs(self, strict: bool = True) -> list[str]:
        """The globs of `ws.search`, else the default ones; strict=False reads a global config that does not parse
        as having none."""
        globs = [value for value in ConfigFile(self.context.global_config, strict=strict).get_all('ws.search') if value]
        if not globs:
            home = str(self.context.home)
            return [f'{home}/', f'{home}/*/', f'{home}/*/*/']
        return [self.context.expand(value) for value in globs]

    def all(self) -> list[Workspace]:
        """Every workspace the search finds, each real path once, in the globs' order, each glob's matches sorted."""
        seen: set[Path] = set()
        found: list[Workspace] = []
        for pattern in self.search_globs():
            for folder in sorted((match.rstrip('/') or '/' for match in glob.glob(pattern)), key=lambda f: f.split('/')):
                if not os.path.isdir(folder) or not is_workspace(folder):
                    continue
                real = _real(folder)
                if real in seen:
                    continue
                seen.add(real)
                found.append(Workspace(real))
        return found

    def find(self, name_or_path: str) -> Workspace | None:
        """The workspace with that name (through the search), or at that path; None when there is none."""
        if not name_or_path:
            return None
        if looks_like_path(name_or_path):
            path = self.context.expand(name_or_path)
            return Workspace(_real(path)) if os.path.isdir(path) and is_workspace(path) else None
        for workspace in self.all():
            if workspace.name == name_or_path:
                return workspace
        if os.path.isdir(name_or_path) and is_workspace(name_or_path):
            return Workspace(_real(name_or_path))
        return None

    def holding(self, path: str) -> Workspace | None:
        """The deepest workspace holding a path (its root, or a file or folder in it)."""
        real = _real(self.context.expand(path))
        if not real.exists():
            return None
        folder = real if real.is_dir() else real.parent
        for candidate in (folder, *folder.parents):
            if is_workspace(candidate):
                return Workspace(candidate)
        return None

    def containing(self, path: str) -> Workspace | None:
        """The deepest workspace holding a path, below the instance: the instance itself is never returned."""
        home = Path(os.path.realpath(self.context.home))
        folder = Path(os.path.realpath(path))
        while folder != Path('/') and folder != home:
            if is_workspace(folder):
                return Workspace(folder)
            folder = folder.parent
        return None

    def instance(self) -> Workspace | None:
        """The workspace at the context's home, when it is one."""
        home = self.context.home
        return Workspace(_real(home)) if is_workspace(home) else None

    def resolve(self) -> Resolved | None:
        """The workspace a command acts on: -C, else $WS_TARGET, else $WS_ACTIVE, else $CLAUDE_PROJECT_DIR."""
        if self.context.target is not None:
            found = self.find(self.context.target)
            return Resolved(found, 'target') if found else None
        env = self.context.environ
        for variable, source in (('WS_TARGET', 'ws-target'), ('WS_ACTIVE', 'ws-active'),
                                 ('CLAUDE_PROJECT_DIR', 'claude-project-dir')):
            folder = env.get(variable)
            if folder and os.path.isdir(folder) and is_workspace(folder):
                return Resolved(Workspace(_real(folder)), source)
        return None

    def require(self, command: str) -> Workspace:
        """The resolved workspace, or NoWorkspace with the line `ws <command>` prints."""
        resolved = self.resolve()
        if resolved is None:
            raise NoWorkspace(f'ws {command}: no active workspace (ws activate <name>, or ws -C <name> {command} ...)')
        return resolved.workspace

    def active(self) -> Workspace | None:
        """The workspace of this shell's environment ($WS_ACTIVE), if any."""
        folder = self.context.environ.get('WS_ACTIVE')
        return Workspace(_real(folder)) if folder and os.path.isdir(folder) else None
