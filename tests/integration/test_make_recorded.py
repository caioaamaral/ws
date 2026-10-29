"""`ws manifest`, `ws package` and `ws workspace` end to end in process (`ws.cli.main`), case by case, against what
the bash scripts printed before the port (recorded/make/, made by record_make.py on the world of make_world.py)."""
import subprocess
from pathlib import Path

import pytest

import make_world as world
from conftest import TOOL
from ws import cli

RECORDED = Path(__file__).parent / 'recorded' / 'make'


@pytest.fixture
def made(tmp_path, monkeypatch):
    """A fresh world, its environment set, run from its home folder; returns the home."""
    home = tmp_path / 'home'
    home.mkdir()
    for name in ('LC_ALL', 'LC_COLLATE', 'GIT_DIR', 'GIT_WORK_TREE', 'EDITOR', 'VISUAL', 'GIT_EDITOR'):
        monkeypatch.delenv(name, raising=False)
    for key, value in world.build(home).items():
        monkeypatch.setenv(key, value)
    monkeypatch.chdir(home)
    return home


@pytest.mark.parametrize('case', world.CASES, ids=[case[0] for case in world.CASES])
def test_prints_what_the_script_printed(case, made, monkeypatch, capfd):
    name, argv, _, setup, shown = case
    setup(made)
    for key, value in world.environ(case, made).items():
        monkeypatch.setenv(key, value)
    code = cli.main(list(argv))
    out, err = capfd.readouterr()
    got = world.report(code, out, err, made, shown)
    assert got == (RECORDED / f'{name}.txt').read_text()
