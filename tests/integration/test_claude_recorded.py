"""`ws claude` end to end in process (`ws.cli.main`), case by case, against what the script printed before the port
(recorded/claude/, made by record_claude.py on the world of claude_world.py)."""
import io
import json
import os
import time
from pathlib import Path

import pytest

import claude_world as world
from ws import cli

RECORDED = Path(__file__).parent / 'recorded' / 'claude'


@pytest.fixture
def stopped(monkeypatch):
    """The clock at NOW in UTC, a terminal 100 columns wide, and the made-up pid alive."""
    monkeypatch.setenv('TZ', 'UTC')
    monkeypatch.setenv('COLUMNS', '100')
    time.tzset()
    monkeypatch.setattr(time, 'time', lambda: world.NOW)
    kill = os.kill
    monkeypatch.setattr(os, 'kill', lambda pid, signal: None if pid == world.PID else kill(pid, signal))
    yield
    monkeypatch.undo()
    time.tzset()


@pytest.mark.parametrize('case', world.CASES, ids=[case[0] for case in world.CASES])
def test_prints_what_the_script_printed(case, instance, stopped, monkeypatch, capsys):
    name, argv, environ, stdin, shown = case
    paths = world.build(instance.home)
    env = {'HOME': str(instance.home), 'PATH': '/usr/bin:/bin', 'LANG': 'C.UTF-8', 'WS_TARGET': str(paths['root'])}
    env.update(environ)
    for key, value in env.items():
        if value == '':
            monkeypatch.delenv(key, raising=False)
        else:
            monkeypatch.setenv(key, value)
    monkeypatch.chdir(paths['root'])
    monkeypatch.setattr('sys.stdin', io.StringIO(json.dumps(stdin) if stdin is not None else ''))
    code = cli.main(['claude', *argv])
    out, err = capsys.readouterr()
    files = {}
    for rel in shown:
        path = paths['root'] / rel
        files[rel] = world.normalize(path.read_text(), instance.home) if path.exists() else None
    got = world.report(code, world.normalize(out, instance.home), world.normalize(err, instance.home), files)
    assert got == (RECORDED / f'{name}.txt').read_text()
