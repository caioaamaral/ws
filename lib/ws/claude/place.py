"""The workspace ws claude acts on, and the user's Claude Code folders, as one value every module takes.

Every session is started from its workspace's root, so the root names its Claude Code project folder
(~/.claude/projects/<root, every non-alphanumeric as ->), where the transcripts and the memory are. The registry of
the workspace's entrypoints and forks is <root>/.claude/sessions.json.
"""
from __future__ import annotations

import glob
import os
import re
from pathlib import Path

from ..config import ConfigFile
from ..context import Context
from ..workspace import Workspaces, is_workspace


class ClaudeError(Exception):
    """A refusal: ws claude prints the message as it is, which names the command (`ws claude: ...`), and exits 1."""


def encode_path(path: str | os.PathLike) -> str:
    """Claude Code's project folder name for a start folder: every non-alphanumeric becomes '-'."""
    return re.sub(r'[^A-Za-z0-9]', '-', str(path))


def stem(name: str) -> str:
    """The file name of a session's brief or requests folder: `/` as `__`, `:` as `--` (`ws/pkg:topic` ->
    `ws__pkg--topic`)."""
    return name.replace('/', '__').replace(':', '--')


def find_root(context: Context) -> Path | None:
    """The workspace: -C, else $WS_TARGET, else $WS_ACTIVE (an activated shell, ws exec), else $CLAUDE_PROJECT_DIR,
    each only when it holds .ws/config; None when none does. As given, not resolved through links: Claude Code keys
    a project by the folder as the session started in it."""
    env = context.environ
    for folder in (context.target, env.get('WS_TARGET'), env.get('WS_ACTIVE'), env.get('CLAUDE_PROJECT_DIR')):
        if folder and is_workspace(folder):
            return Path(os.path.normpath(folder))
    return None


class Place:
    """One workspace (`root`) as ws claude sees it, with the user's Claude Code folders. `found` is False when no
    workspace was found and the root is the current folder, as only `relocate` and `list --all` accept."""

    def __init__(self, context: Context, root: Path, found: bool = True):
        self.context = context
        self.root = Path(root)
        self.found = found
        self.claude_home = context.user_home / '.claude'
        self.projects = self.claude_home / 'projects'
        self.project = self.projects / encode_path(self.root)
        self.registry_file = self.root / '.claude' / 'sessions.json'
        self._conf: dict | None = None

    @classmethod
    def of(cls, context: Context) -> Place:
        root = find_root(context)
        return cls(context, root or Path.cwd(), root is not None)

    def at(self, root: str | os.PathLike) -> Place:
        """The same user's view of another workspace."""
        return Place(self.context, Path(root))

    def env(self, name: str, default: str | None = None) -> str | None:
        return self.context.environ.get(name, default)

    def child_environ(self, **extra: str) -> dict[str, str]:
        """The environment of a program ws claude starts (claude): this run's, with what the dispatcher exported to
        the commands before the port (WS_TOOL, WS_HOME, WS_COMMAND, and WS_TARGET for -C)."""
        environ = dict(self.context.environ, WS_TOOL=str(self.context.tool), WS_HOME=str(self.context.home),
                       WS_COMMAND='claude')
        if self.context.target is not None:
            environ['WS_TARGET'] = self.context.target
        environ.update(extra)
        return environ

    @property
    def home(self) -> Path:
        return self.context.user_home

    @property
    def memory(self) -> Path:
        return self.project / 'memory'

    @property
    def requests_dir(self) -> Path:
        return self.root / '.ws' / 'agents' / 'requests'

    @property
    def briefs_dir(self) -> Path:
        return self.root / '.ws' / 'agents' / 'briefs'

    @property
    def peers_state(self) -> Path:
        return self.context.state / 'peers'

    @property
    def conf(self) -> dict:
        """The workspace's .ws/config as {key: value}: the workspace.* keys under their short names (name, kind,
        group), every key also under its full name (workspace.name, claude.channel)."""
        if self._conf is None:
            self._conf = read_conf(self.root)
        return self._conf

    @property
    def name(self) -> str:
        """workspace.name of its .ws/config, else its folder name."""
        return self.conf.get('name') or self.root.name

    def short(self, path: str | os.PathLike) -> str:
        """A path as the user reads it: the root as ~/<root>, the home as ~."""
        text = str(path)
        root, home = self.root, self.home
        label = '~/' + str(root.relative_to(home)) if root.is_relative_to(home) else str(root)
        for base, shown in ((root, label), (home, '~')):
            if text.startswith(str(base)):
                return shown + text[len(str(base)):]
        return text

    def short_rel(self, path: str | os.PathLike) -> str:
        """A path relative to the root, else as short() shows it."""
        path = Path(path)
        try:
            return str(path.relative_to(self.root))
        except ValueError:
            return self.short(path)

    def workspaces(self) -> list[Path]:
        """Every workspace root the search finds, resolved, once each, in the order of the globs, each glob's
        matches sorted."""
        found = []
        # Not strict: a broken global config must not silence the hooks, which run on every prompt.
        for pattern in Workspaces(self.context).search_globs(strict=False):
            for folder in sorted(glob.glob(pattern)):
                folder = Path(folder.rstrip('/') or '/')
                if folder.is_dir() and is_workspace(folder) and folder.resolve() not in found:
                    found.append(folder.resolve())
        return found


def read_conf(root: str | os.PathLike) -> dict:
    """A workspace's .ws/config as {key: value}, keys as `git config --list` gives them; {} when it does not read."""
    conf = {}
    for key, value in ConfigFile(Path(root) / '.ws' / 'config', strict=False).items():
        conf[key] = value if value is not None else ''
        if key.startswith('workspace.'):
            conf[key[len('workspace.'):]] = conf[key]
    return conf
