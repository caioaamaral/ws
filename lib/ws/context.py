"""What one run of `ws` knows from its environment, read once by the CLI.

No other module reads `os.environ`: they take a Context, so a spec builds one from `tmp_path` folders.
"""
from __future__ import annotations

import os
from pathlib import Path

# The package's checkout: lib/ws/context.py -> the folder holding lib/.
TOOL = Path(__file__).resolve().parent.parent.parent


class Context:
    """home: where the workspaces are ($WS_HOME, else ~/ws); user_home: $HOME; tool: the ws package's checkout;
    data: ~/.local/share/ws (the built-in templates); state: ~/.local/state/ws (the ci stamps); global_config:
    ~/.config/ws/config; environ: the environment, for the few lookups that need it; target: the workspace asked for
    with -C. The tool is always this checkout, whatever WS_TOOL the environment holds, as the bash bin/ws had it: a
    session started through another checkout's ws inherits its WS_TOOL, which may be gone. A plain class rather than
    a dataclass: every hook command builds one, and dataclasses costs a few milliseconds to import."""

    __slots__ = ('home', 'user_home', 'tool', 'data', 'state', 'global_config', 'environ', 'target')

    def __init__(self, home, user_home, tool, data, state, global_config, environ=None, target=None):
        self.home: Path = home
        self.user_home: Path = user_home
        self.tool: Path = tool
        self.data: Path = data
        self.state: Path = state
        self.global_config: Path = global_config
        self.environ: dict = environ if environ is not None else {}
        self.target: str | None = target

    @classmethod
    def from_environ(cls, environ=None, target: str | None = None, tool: Path | None = None) -> Context:
        """The context of this run; tool only for specs, which give a made-up checkout."""
        env = dict(os.environ if environ is None else environ)
        user_home = Path(env.get('HOME') or os.path.expanduser('~'))
        config_home = Path(env.get('XDG_CONFIG_HOME') or user_home / '.config')
        data_home = Path(env.get('XDG_DATA_HOME') or user_home / '.local/share')
        state_home = Path(env.get('XDG_STATE_HOME') or user_home / '.local/state')
        return cls(
            home=Path(env.get('WS_HOME') or user_home / 'ws'),
            user_home=user_home,
            tool=tool or TOOL,
            data=Path(env.get('WS_DATA') or data_home / 'ws'),
            state=state_home / 'ws',
            global_config=Path(env.get('WS_GLOBAL_CONFIG') or config_home / 'ws/config'),
            environ=env,
            target=target,
        )

    def shown(self, path: str | os.PathLike) -> str:
        """A path as the user reads it, ~ for their home."""
        text = str(path)
        home = str(self.user_home)
        if text == home:
            return '~'
        if text.startswith(home + '/'):
            return '~' + text[len(home):]
        return text

    def expand(self, path: str) -> str:
        """~ and ~/ at the start of a path, as the shell would expand them."""
        if path == '~':
            return str(self.user_home)
        if path.startswith('~/'):
            return str(self.user_home) + path[1:]
        return path
