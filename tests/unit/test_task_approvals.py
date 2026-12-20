"""ws.task.approvals: the inbox item of type `approval`, which records the user's yes to a fork's exact commands."""
import os

import pytest

from test_task import data, fields_of, root, started, task_dir, ws  # noqa: F401 (fixtures)
from ws.claude import requests, sessions
from ws.claude.place import Place
from ws.context import Context
from ws.task import TaskError, approvals

OLD, NEW = 'a' * 40, 'b' * 40
PUSH = f'git -C src/driver push --force-with-lease=fix-x:{OLD} origin {NEW}:refs/heads/fix-x'


def describe_the_commands():
    @pytest.mark.parametrize('command', [
        PUSH, 'git -C src/driver push origin fix-x', 'git -C src/driver rebase --onto main old fix-x',
        'gh pr close 4 --comment "not; needed"'])
    def it_takes_one_simple_command(command):
        assert approvals.check_command(f' {command} ') == command

    @pytest.mark.parametrize('command', [
        '', 'a; b', 'a && b', 'a | b', 'a > f', 'a $(b)', 'a `b`', 'a $B', 'a\nb', 'a "b', 'a & b'])
    def it_refuses_anything_else(command):
        with pytest.raises(TaskError):
            approvals.check_command(command)

    @pytest.mark.parametrize('command', [
        'git push -f origin fix-x', 'git push --force origin fix-x', 'git push -uf origin fix-x',
        'git push origin +fix-x', 'git push --mirror origin', 'git push --force-with-lease origin fix-x',
        f'git push --force-with-lease=fix-x:{OLD} origin fix-x',
        f'git push --force-with-lease=fix-x:{OLD} origin {NEW}:refs/heads/main',
        f'git push --force-with-lease=fix-x:{OLD[:8]} origin {NEW}:refs/heads/fix-x',
        f'git push --force --force-with-lease=fix-x:{OLD} origin {NEW}:refs/heads/fix-x',
        f'git push --force-with-lease=fix-x:{OLD} origin {NEW}:refs/heads/fix-x main',
        'env A=b /usr/bin/git push --force origin fix-x'])
    def it_refuses_a_force_push_that_does_not_name_both_commits(command):
        with pytest.raises(TaskError, match='names both commits'):
            approvals.check_command(command)


@pytest.fixture
def task(ws, root):  # noqa: F811
    """started(), with the lead and s1's fork in their places."""
    started(ws)
    for path, key, name in ((task_dir(root) / 'task.md', 'lead', 'robots-sim:lead'),
                            (task_dir(root) / 'subtasks' / 's1.md', 'fork', 'robots-sim:s1')):
        text = path.read_text()
        assert f'\n{key}: null\n' in text
        path.write_text(text.replace(f'\n{key}: null\n', f'\n{key}: {name}\n'))
    return task_dir(root)


def add(ws, *extra, who='s1', **given):  # noqa: F811
    return ws('inbox', 'add', 'bridge', '--type', 'approval', '--title', 'Push fix-x', '--for', who,
              '--command', PUSH, *extra, **given)


def asked_of(root, name):  # noqa: F811
    place = Place(Context.from_environ({'HOME': str(root.parent.parent)}, target=str(root)), root)
    return [r['text'] for r in requests.read_all(place) if r['for'] == name]


def describe_an_approval():
    def it_holds_the_fork_and_its_commands(ws, task):  # noqa: F811
        assert add(ws, '--command', 'git -C src/driver fetch', session='f-lead')[0] == 0
        item = fields_of(task / 'inbox' / 'i5.md')
        assert item['fork'] == 'robots-sim:s1' and item['commands'] == [PUSH, 'git -C src/driver fetch']
        assert item['refs'] == ['s1']
        shown = data(ws, 'inbox', 'list')['items'][0]
        assert (shown['type'], shown['fork'], shown['commands'][0]) == ('approval', 'robots-sim:s1', PUSH)
        for command in (('inbox', 'list'), ('show', 'bridge')):
            assert f'robots-sim:s1 runs: {PUSH}' in ws(*command)[1]

    def it_leaves_the_other_items_without_them(ws, task):  # noqa: F811
        item = data(ws, 'inbox', 'add', 'bridge', '--type', 'contract', '--title', 't', '--refs', 's1')
        assert item['fork'] is None and item['commands'] == [] and 'commands' not in fields_of(task / 'inbox' / 'i5.md')

    def it_is_the_leads_to_open(ws, task):  # noqa: F811
        code, _, err = add(ws, session='f-1')
        assert code == 1 and 'a worker sends its lead the exact commands' in err

    @pytest.mark.parametrize('args, said', [
        (('--type', 'approval', '--for', 's1'), 'names who runs the commands'),
        (('--type', 'approval', '--command', PUSH), 'names who runs the commands'),
        (('--type', 'approval', '--command', PUSH, '--for', 's2'), 'no fork holds it'),
        (('--type', 'approval', '--command', PUSH, '--for', 'me'), 'is a subtask'),
        (('--type', 'contract', '--command', PUSH), 'go with --type approval')])
    def it_refuses_one_that_is_not_whole(ws, task, args, said):  # noqa: F811
        code, _, err = ws('inbox', 'add', 'bridge', '--title', 't', *args)
        assert code == 1 and said in err and not (task / 'inbox' / 'i5.md').exists()


def describe_the_answer():
    @pytest.mark.parametrize('session', ['f-lead', 'f-1'])
    def it_is_refused_to_a_session(ws, task, session):  # noqa: F811
        add(ws)
        code, _, err = ws('inbox', 'approve', 'bridge', 'i5', session=session)
        assert code == 1 and "the user's alone" in err and fields_of(task / 'inbox' / 'i5.md')['status'] == 'open'

    def it_is_refused_below_a_session_that_emptied_its_environment(ws, task, monkeypatch):  # noqa: F811
        add(ws)
        monkeypatch.setattr(sessions, 'running', lambda place: {'f-1': {'sessionId': 'f-1', 'pid': os.getppid()}})
        code, _, err = ws('inbox', 'approve', 'bridge', 'i5')
        assert code == 1 and "the user's alone" in err

    def it_goes_to_the_fork_and_the_lead(ws, root, task):  # noqa: F811
        add(ws)
        assert ws('inbox', 'approve', 'bridge', 'i5', '--note', 'go')[0] == 0
        fork, = asked_of(root, 'robots-sim:s1')
        assert PUSH in fork and 'exactly as written' in fork and 'usual permission prompt still comes' in fork
        assert 'Note: go' in fork
        lead = asked_of(root, 'robots-sim:lead')[-1]
        assert 'robots-sim:s1 is told so' in lead and 'exactly as written' not in lead

    def it_gives_the_lead_its_own_commands_once(ws, root, task):  # noqa: F811
        add(ws, who='lead')
        before = len(asked_of(root, 'robots-sim:lead'))
        ws('inbox', 'approve', 'bridge', 'i5')
        told = asked_of(root, 'robots-sim:lead')[before:]
        assert len(told) == 1 and PUSH in told[0] and 'exactly as written' in told[0]

    @pytest.mark.parametrize('verb', ['changes', 'park'])
    def it_tells_the_fork_not_to_run_them(ws, root, task, verb):  # noqa: F811
        add(ws)
        assert ws('inbox', verb, 'bridge', 'i5', '--note', 'not yet')[0] == 0
        fork, = asked_of(root, 'robots-sim:s1')
        assert 'Do not run' in fork and PUSH in fork and 'exactly as written' not in fork
