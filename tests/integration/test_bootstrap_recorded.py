"""`ws bootstrap` end to end in process (`ws.cli.main`), case by case, against what the bash printed before the port
(recorded/bootstrap/, made by record_bootstrap.py on the machines of bootstrap_world.py)."""
import os
from pathlib import Path

import pytest

import bootstrap_world as world
from ws import cli
from ws.commands import COMMANDS
from ws.commands import bootstrap

RECORDED = Path(__file__).parent / 'recorded' / 'bootstrap'
TOOL = Path(__file__).resolve().parent.parent.parent


@pytest.fixture(scope='session')
def mirror(tmp_path_factory) -> Path:
    return world.path_mirror(tmp_path_factory.mktemp('path') / 'bin')


@pytest.mark.parametrize('case', world.CASES, ids=[case[0] for case in world.CASES])
def test_prints_what_the_bash_printed(case, tmp_path, mirror, monkeypatch, capfd):
    monkeypatch.setitem(COMMANDS, 'bootstrap', ('ws.commands.bootstrap', ''))
    monkeypatch.setattr(bootstrap, 'UNREAL', tmp_path / 'no-engine')
    sandbox = tmp_path / 'sandbox'
    sandbox.mkdir()
    made, argv = world.prepare(sandbox, TOOL, mirror, case)
    for name in list(os.environ):
        if name not in made.env:
            monkeypatch.delenv(name)
    for name, value in made.env.items():
        monkeypatch.setenv(name, value)
    monkeypatch.chdir(sandbox)
    code = cli.main(argv)
    out, err = capfd.readouterr()
    assert world.report(made, code, out, err, case[3]) == (RECORDED / f'{case[0]}.txt').read_text()
