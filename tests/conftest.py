"""Fixtures shared by the unit and integration specs: a made-up instance of workspaces under tmp_path."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pytest

from ws.context import Context

TOOL = Path(__file__).resolve().parent.parent


def write_config(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')
    return path


def make_workspace(root: Path, name: str, kind: str = 'packages', group: str | None = None, extra: str = '') -> Path:
    group_line = f'\tgroup = {group}\n' if group else ''
    write_config(root / '.ws' / 'config', f'[workspace]\n\tname = {name}\n\tkind = {kind}\n{group_line}{extra}')
    return root


@dataclass
class Instance:
    """`home`: the user's HOME; `ws`: the instance hub-1 at home/ws, holding robots-sim (group robots) and renderer."""
    home: Path
    ws: Path

    def context(self, target: str | None = None, tool: Path | None = None, **environ: str) -> Context:
        env = {'HOME': str(self.home), 'PATH': '/usr/bin:/bin', **environ}
        return Context.from_environ(env, target=target, tool=tool)

    @property
    def robots_sim(self) -> Path:
        return self.ws / 'robots' / 'robots-sim'

    @property
    def renderer(self) -> Path:
        return self.ws / 'renderer'


@pytest.fixture
def instance(tmp_path: Path) -> Instance:
    home = tmp_path / 'home'
    ws = home / 'ws'
    make_workspace(ws, 'hub-1', 'instance', extra='[workspace "robots-sim"]\n\tpath = robots/robots-sim\n'
                                                 '[workspace "renderer"]\n\tpath = renderer\n')
    make_workspace(ws / 'robots' / 'robots-sim', 'robots-sim', 'autoproj', 'robots')
    make_workspace(ws / 'renderer', 'renderer', 'packages')
    (ws / 'robots' / 'notes').mkdir(parents=True)  # a folder that is not a workspace
    return Instance(home, ws)


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch):
    """No workspace or session of the machine running the specs: its WS_*, CLAUDE_* (the session running them) and
    XDG_* folders go."""
    import os
    for name in list(os.environ):
        if name.startswith(('WS_', 'XDG_', 'CLAUDE_')) or name in ('NO_COLOR', 'MCP_PROTOCOL_NEGOTIATION'):
            monkeypatch.delenv(name)
