"""`ws housekeeping` end to end in process (`ws.cli.main`), case by case, against what the bash command printed before
the port (recorded/housekeeping/, made by record_housekeeping.py on the world of housekeeping_world.py)."""
import time
from pathlib import Path

import pytest

import housekeeping_world as world
from ws import cli

RECORDED = Path(__file__).parent / 'recorded' / 'housekeeping'


@pytest.fixture
def utc(monkeypatch):
    monkeypatch.setenv('TZ', 'UTC')
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


@pytest.mark.parametrize('case', world.CASES, ids=[case[0] for case in world.CASES])
def test_prints_what_the_bash_command_printed(case, instance, utc, monkeypatch, capsys):
    name, argv, setup, shown = case
    paths = world.build(instance.home)
    env = {'HOME': str(instance.home), 'PATH': '/usr/bin:/bin', 'LANG': 'C.UTF-8'}
    env.update(setup(instance.home, paths))
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    monkeypatch.chdir('/')
    code = cli.main(argv)
    out, err = capsys.readouterr()
    got = world.report(code, world.normalize(out, instance.home), world.normalize(err, instance.home),
                       world.files(paths['ws'], shown, instance.home), world.links(paths['ws']))
    assert got == (RECORDED / f'{name}.txt').read_text()
