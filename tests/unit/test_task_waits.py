"""ws.task.waits: a task fork waiting on the user in its own session, as the hook task-wait.py records it, in `ws task
inbox list`, `show` and `list` (JSON and text), and `ws task wait clear`."""
import json
import time

import pytest

from ws.claude import registry, sessions
from ws.context import Context
from ws.task import cli

NOW = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())


@pytest.fixture
def root(tmp_path, monkeypatch):
    root = tmp_path / 'home' / 'ws' / 'robots-sim'
    (root / '.ws').mkdir(parents=True)
    (root / '.claude').mkdir()
    (root / '.ws' / 'config').write_text('[workspace]\n\tname = robots-sim\n')
    registry.save({'entrypoints': {'robots-sim': {'id': 'e-1', 'scope': 'workspace'}},
                   'forks': {'f-lead': {'name': 'robots-sim:lead', 'entrypoint': 'robots-sim',
                                        'task': 'renderer/bridge', 'subtask': ''},
                             'f-1': {'name': 'robots-sim:s1', 'entrypoint': 'robots-sim',
                                     'task': 'renderer/bridge', 'subtask': 's1'},
                             'f-2': {'name': 'robots-sim:s2', 'entrypoint': 'robots-sim',
                                     'task': 'renderer/bridge', 'subtask': 's2'}}},
                  root / '.claude' / 'sessions.json')
    return root


@pytest.fixture
def live(monkeypatch):
    """The session ids whose Claude Code process runs: every fork, unless a spec takes one out."""
    running = {'f-lead', 'f-1', 'f-2'}
    monkeypatch.setattr(sessions, 'running', lambda place: {sid: {'sessionId': sid} for sid in running})
    return running


@pytest.fixture
def ws(root, live, capsys):
    def run(*args):
        environ = {'HOME': str(root.parent.parent), 'WS_HOME': str(root.parent)}
        code = cli.main(Context.from_environ(environ, target=str(root)), list(args))
        out, err = capsys.readouterr()
        return code, out, err
    run('new', 'bridge', '--package', 'renderer', '--goal', 'Expose the lidar', '--accept', 'reaches')
    run('inbox', 'add', 'bridge', '--type', 'gate', '--gate', 'G0', '--title', 'the spec')
    run('inbox', 'approve', 'bridge', 'i1')
    run('subtask', 'propose', 'bridge', '--title', 'adapter', '--why', 'a', '--paths', 'src/a/**')
    run('subtask', 'propose', 'bridge', '--title', 'endpoint', '--why', 'b', '--paths', 'src/b/**')
    run('inbox', 'add', 'bridge', '--type', 'gate', '--gate', 'G1', '--title', 'the split', '--refs', 's1', 's2')
    run('inbox', 'approve', 'bridge', 'i4')
    return run


def data(ws, *args):
    code, out, err = ws(*args, '--json')
    assert code == 0, err
    return json.loads(out)


def wait(root, session_id, kind='denied', subtask='', what='Bash: git push --force origin x', **given):
    """A wait file as task-wait.py writes it; the subtask by default the fork's."""
    folder = root.parent.parent / '.local' / 'state' / 'ws' / 'waits'
    folder.mkdir(parents=True, exist_ok=True)
    names = {'f-lead': 'robots-sim:lead', 'f-1': 'robots-sim:s1', 'f-2': 'robots-sim:s2'}
    if subtask == '':
        subtask = {'f-1': 's1', 'f-2': 's2'}.get(session_id)
    record = {'session_id': session_id, 'session': names.get(session_id), 'workspace': 'robots-sim',
              'workspace_root': str(root), 'task': 'renderer/bridge', 'subtask': subtask, 'kind': kind,
              'what': what, 'tool': {'name': 'Bash', 'input_sha': 'abc'}, 'shown': True, 'ended': False,
              'since': NOW, **given}
    (folder / f'{session_id}.json').write_text(json.dumps(record))
    return folder / f'{session_id}.json'


def describe_the_json():
    def it_lists_the_waits_of_running_sessions_in_inbox_list_show_and_list(ws, root):
        wait(root, 'f-1')
        wait(root, 'f-lead', kind='question', subtask=None, what='Which gate first?', since='2026-01-01T10:00:00Z')
        found = data(ws, 'inbox', 'list')['waits']
        assert [(w['session'], w['role'], w['kind'], w['ended']) for w in found] == [
            ('robots-sim:lead', 'lead', 'question', False), ('robots-sim:s1', 'worker', 'denied', False)]
        assert set(found[1]) == {'session_id', 'session', 'workspace', 'workspace_root', 'task', 'subtask', 'kind',
                                 'what', 'ended', 'since', 'role'}
        assert [w['session'] for w in data(ws, 'show', 'bridge')['waits']] == ['robots-sim:lead', 'robots-sim:s1']
        assert data(ws, 'list')['tasks'][0]['waiting'] == 2

    def it_keeps_the_items_as_they_were(ws, root):
        shown = data(ws, 'inbox', 'list')
        assert shown['version'] == 1 and shown['waits'] == [] and isinstance(shown['items'], list)
        assert data(ws, 'list')['tasks'][0]['waiting'] == 0

    def it_leaves_a_hidden_wait_out(ws, root):
        wait(root, 'f-1', kind='permission', shown=False)
        assert data(ws, 'inbox', 'list')['waits'] == []
        assert data(ws, 'list')['tasks'][0]['waiting'] == 0


def describe_a_session_not_running():
    def it_drops_a_permission_wait(ws, root, live):
        wait(root, 'f-1', kind='permission')
        live.discard('f-1')
        assert data(ws, 'inbox', 'list')['waits'] == []

    @pytest.mark.parametrize('kind', ['denied', 'question'])
    def it_lists_the_other_kinds_as_ended(ws, root, live, kind):
        wait(root, 'f-1', kind=kind)
        live.discard('f-1')
        assert [(w['kind'], w['ended']) for w in data(ws, 'inbox', 'list')['waits']] == [(kind, True)]

    def it_lists_a_wait_the_hook_marked_ended_as_ended(ws, root):
        wait(root, 'f-1', ended=True)
        assert data(ws, 'inbox', 'list')['waits'][0]['ended'] is True


def describe_nothing_left_to_answer():
    @pytest.mark.parametrize('state', ['done', 'parked'])
    def it_leaves_out_the_wait_of_a_subtask_done_or_parked(ws, root, state):
        wait(root, 'f-1')
        wait(root, 'f-2')
        assert ws('subtask', 'done' if state == 'done' else 'park', 'bridge', 's1')[0] == 0
        assert [w['subtask'] for w in data(ws, 'inbox', 'list')['waits']] == ['s2']

    def it_leaves_out_the_leads_wait_once_the_task_is_done_not_while_merging(ws, root):
        wait(root, 'f-lead', kind='question', subtask=None)
        task_md = next((root / 'tasks' / 'renderer' / 'bridge').glob('task*.md'))
        text = task_md.read_text()
        task_md.write_text(text.replace('status: active', 'status: merging', 1))
        assert [w['role'] for w in data(ws, 'inbox', 'list')['waits']] == ['lead']
        task_md.write_text(text.replace('status: active', 'status: done', 1))
        assert data(ws, 'inbox', 'list')['waits'] == []

    def it_leaves_out_another_tasks_or_workspaces_wait(ws, root):
        wait(root, 'f-1', task='renderer/other')
        wait(root, 'f-2', workspace_root='/elsewhere')
        assert data(ws, 'inbox', 'list')['waits'] == []


def describe_the_workspace_root():
    def it_lists_and_clears_a_wait_written_through_a_linked_root_or_with_a_trailing_slash(ws, root):
        link = root.parent / 'linked-robots-sim'
        link.symlink_to(root)
        wait(root, 'f-1', workspace_root=str(link))
        wait(root, 'f-2', workspace_root=str(root) + '/')
        assert [w['session'] for w in data(ws, 'inbox', 'list')['waits']] == ['robots-sim:s1', 'robots-sim:s2']
        assert data(ws, 'list')['tasks'][0]['waiting'] == 2
        assert ws('wait', 'clear', 'bridge', 'robots-sim:s1')[1].startswith('cleared the denied wait')
        assert [w['session'] for w in data(ws, 'inbox', 'list')['waits']] == ['robots-sim:s2']


def describe_wait_clear():
    def it_removes_an_ended_wait_by_the_sessions_name(ws, root, live):
        path = wait(root, 'f-1')
        live.discard('f-1')
        code, out, _ = ws('wait', 'clear', 'bridge', 'robots-sim:s1')
        assert code == 0 and out.startswith('cleared the denied wait of robots-sim:s1: Bash: git push')
        assert not path.exists() and data(ws, 'inbox', 'list')['waits'] == []

    def it_says_when_there_is_nothing(ws, root):
        code, out, _ = ws('wait', 'clear', 'bridge', 'robots-sim:s2')
        assert code == 0 and out.strip() == 'no wait of robots-sim:s2 on renderer/bridge'


def describe_the_text():
    def it_prints_the_waits_after_the_items(ws, root, live):
        wait(root, 'f-1', since=NOW[:11] + '18:03:34Z')
        wait(root, 'f-2', kind='question', what="I'm still waiting on your two approvals.",
             since=NOW[:11] + '20:40:00Z')
        live.discard('f-2')
        out = ws('inbox', 'list')[1]
        assert out.endswith('waiting in their session:\n'
                            '  renderer/bridge  s1  robots-sim:s1  denied since 18:03: Bash: git push --force origin x\n'
                            '  renderer/bridge  s2  robots-sim:s2  question since 20:40 (ended, resume to answer): '
                            "I'm still waiting on your two approvals.\n")
        show = ws('show', 'bridge')[1]
        assert 'waiting:\n  s1  robots-sim:s1  denied since 18:03: Bash: git push --force origin x\n' in show

    def it_dates_a_wait_from_another_day(ws, root):
        wait(root, 'f-lead', kind='question', subtask=None, what='Which first?', since='2026-01-02T09:05:00Z')
        assert '  renderer/bridge  lead  robots-sim:lead  question since 01-02 09:05: Which first?' \
            in ws('inbox', 'list')[1]
