"""The task layer end to end in process (`ws.cli.main`): a task, its lead and two subtasks forked into it, one fork
proposing a third, the user approving it from the command line, the lead receiving the answer as a request, and all
of it in `ws task show --json` (the plan's demo of phase 2)."""
import io
import json
import os

import pytest

from conftest import make_workspace
from ws import cli
from ws.claude import registry, sessions


@pytest.fixture
def ws(instance, monkeypatch, capsys):
    root = make_workspace(instance.ws / 'robots-sim-2', 'robots-sim')
    (root / '.claude').mkdir()
    registry.save({'entrypoints': {'robots-sim': {'id': 'e-1', 'scope': 'workspace'}}, 'forks': {}},
                  root / '.claude' / 'sessions.json')
    for key, value in {'HOME': str(instance.home), 'PATH': '/usr/bin:/bin', 'WS_TARGET': str(root)}.items():
        monkeypatch.setenv(key, value)
    monkeypatch.chdir(root)
    monkeypatch.setattr(sessions, 'running', lambda place: {})
    started = []
    monkeypatch.setattr(os, 'execvpe', lambda file, argv, environ: started.append(environ))

    def run(*argv, session=None, expect=0):
        if session:
            monkeypatch.setenv('CLAUDE_CODE_SESSION_ID', session)
        else:
            monkeypatch.delenv('CLAUDE_CODE_SESSION_ID', raising=False)
        monkeypatch.setattr('sys.stdin', io.StringIO(''))
        code = cli.main(list(argv))
        out, err = capsys.readouterr()
        assert code == expect, err
        return out
    run.root, run.started = root, started
    return run


def fork_id(root, name):
    return next(i for i, f in registry.load(root / '.claude' / 'sessions.json')['forks'].items()
                if f['name'] == name)


def test_the_demo(ws):
    ws('task', 'new', 'lidar-bridge', '--package', 'renderer', '--goal', 'Bring the lidar into the renderer',
       '--accept', 'the point cloud is drawn', '--accept', 'under 5 ms added')
    ws('task', 'inbox', 'add', 'lidar-bridge', '--type', 'gate', '--gate', 'G0', '--title', 'The spec')
    ws('task', 'inbox', 'approve', 'lidar-bridge', 'i1')
    ws('claude', 'fork', 'robots-sim', 'lidar-lead', '--task', 'lidar-bridge', '--lead')
    lead = fork_id(ws.root, 'robots-sim:lidar-lead')
    ws('task', 'subtask', 'propose', 'lidar-bridge', '--title', 'Read the lidar', '--why', 'the device side',
       '--paths', 'src/driver/**', session=lead)
    ws('task', 'subtask', 'propose', 'lidar-bridge', '--title', 'Draw the points', '--why', 'the renderer side',
       '--paths', 'src/view/**', session=lead)
    ws('task', 'inbox', 'add', 'lidar-bridge', '--type', 'gate', '--gate', 'G1', '--title', 'The split',
       '--refs', 's1', 's2', session=lead)
    ws('task', 'inbox', 'approve', 'lidar-bridge', 'i4')
    ws('claude', 'fork', 'robots-sim', 'driver', '--task', 'lidar-bridge', '--subtask', 's1')
    ws('claude', 'fork', 'robots-sim', 'view', '--task', 'lidar-bridge', '--subtask', 's2')
    assert ws.started[-1]['WS_TASK'] == 'renderer/lidar-bridge' and ws.started[-1]['WS_SUBTASK'] == 's2'
    driver = fork_id(ws.root, 'robots-sim:driver')
    proposed = json.loads(ws('task', 'subtask', 'propose', 'lidar-bridge', '--title', 'A point type',
                             '--why', 'both sides share it', '--json', session=driver))
    assert proposed['parent'] == 's1' and proposed['proposed_by'] == 'robots-sim:driver'
    said = ws('task', 'inbox', 'approve', 'lidar-bridge', proposed['item'], '--note', 'keep it small')
    assert 'subtasks s3 active' in said and 'request' in said
    shown = json.loads(ws('task', 'show', 'renderer/lidar-bridge', '--json'))
    assert shown['task']['lead'] == 'robots-sim:lidar-lead' and shown['task']['next_gate'] == 'G2'
    assert [(s['id'], s['status'], s['fork']) for s in shown['subtasks']] == [
        ('s1', 'active', 'robots-sim:driver'), ('s2', 'active', 'robots-sim:view'), ('s3', 'active', None)]
    assert shown['subtasks'][0]['session']['state'] == 'stopped' and shown['subtasks'][2]['session'] is None
    item = next(i for i in shown['inbox'] if i['id'] == proposed['item'])
    assert item['status'] == 'approved' and item['note'] == 'keep it small' and item['from'] == 'robots-sim:driver'
    # the lead got the answers given since it was forked: G1, then the proposal
    requests = sorted((ws.root / '.ws' / 'agents' / 'requests' / 'robots-sim--lidar-lead').glob('*.md'))
    texts = [path.read_text() for path in requests]
    assert len(texts) == 2 and any('item i4' in t for t in texts) and any('keep it small' in t for t in texts)
    listed = json.loads(ws('claude', 'list', '--json'))['workspaces'][0]['entrypoints'][0]['forks']
    assert {f['name']: f['subtask'] for f in listed} == {'robots-sim:lidar-lead': '', 'robots-sim:driver': 's1',
                                                         'robots-sim:view': 's2'}
    # the driver's own brief refuses a question that is not --side
    out = ws('claude', 'brief', 'ask', 'Which point type?', session=driver, expect=1)
    assert out == ''
