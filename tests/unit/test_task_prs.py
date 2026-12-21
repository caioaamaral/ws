"""ws.task.prs: a subtask and its task are done only once their PRs are merged. `gh` is a fake that reads each PR's
state from a file; the real one never runs."""
import json

import pytest

from test_task import data, fields_of, root, started, task_dir, ws  # noqa: F401  (root and ws are fixtures)
from ws.claude import requests
from ws.lib import frontmatter
from ws.task import store


@pytest.fixture
def gh(tmp_path, monkeypatch):
    """Sets what the fake `gh` says: gh('someone/adapter#5', 'OPEN'); a PR it was not given fails. `gh.calls()`: the
    PRs read so far."""
    states = tmp_path / 'gh-states'
    states.mkdir()
    log = tmp_path / 'gh-log'
    log.touch()
    (tmp_path / 'bin').mkdir()
    program = tmp_path / 'bin' / 'gh'
    program.write_text(f'''#!/bin/sh
ref="$(echo "$5" | tr / _)#$3"
echo "$1 $2 $5#$3" >>{log}
[ -f "{states}/$ref" ] || {{ echo "could not resolve $ref" >&2; exit 1; }}
cat "{states}/$ref"
''')
    program.chmod(0o755)
    from ws.context import Context
    original = Context.from_environ
    path = f"{tmp_path / 'bin'}:/usr/bin:/bin"
    monkeypatch.setattr(Context, 'from_environ', lambda environ, **given: original({'PATH': path, **environ}, **given))

    def say(ref, state):
        (states / ref.replace('/', '_')).write_text(state + '\n')
    say.calls = lambda: [line.split()[-1] for line in log.read_text().splitlines()]
    return say


@pytest.fixture
def sent(monkeypatch):
    """The requests sent: [(to, text)]."""
    found = []
    monkeypatch.setattr(requests, 'ask', lambda place, to, text, now, queue=False:
                        found.append((to, text)) or f'request to {to}')
    return found


def give(root, sid, **fields):  # noqa: F811
    path = task_dir(root) / 'subtasks' / f'{sid}.md'
    old, body = frontmatter.read(path.read_text())
    store.write(path, {**old, **fields}, body, store.SUBTASK_FIELDS)


def set_lead(root, name='robots-sim:lead'):  # noqa: F811
    path = task_dir(root) / 'task.md'
    old, body = frontmatter.read(path.read_text())
    store.write(path, {**old, 'lead': name}, body, store.TASK_FIELDS)


def status(root):  # noqa: F811
    return fields_of(task_dir(root) / 'task.md')['status']


def approve_g3(ws):  # noqa: F811
    ws('inbox', 'add', 'bridge', '--type', 'gate', '--gate', 'G3', '--title', 'integration')
    return ws('inbox', 'approve', 'bridge', 'i5')


def describe_subtask_pr():
    def it_keeps_the_prs_in_the_subtask_with_their_state(ws, root, gh):  # noqa: F811
        started(ws)
        gh('someone/adapter#5', 'OPEN')
        gh('someone/view#7', 'MERGED')
        made = data(ws, 'subtask', 'pr', 'bridge', 's1', 'someone/adapter#5',
                    'https://github.com/someone/view/pull/7')
        expected = [{'ref': 'someone/adapter#5', 'state': 'open'}, {'ref': 'someone/view#7', 'state': 'merged'}]
        assert made['prs'] == expected
        assert fields_of(task_dir(root) / 'subtasks' / 's1.md')['prs'] == expected

    def it_takes_the_owner_from_the_packages_origin(ws, root, gh):  # noqa: F811
        import subprocess
        started(ws)
        gh('someone/adapter#5', 'OPEN')
        clone = root / 'src' / 'adapter'
        clone.mkdir(parents=True)
        subprocess.run(['git', 'init', '-q', str(clone)], check=True)
        subprocess.run(['git', '-C', str(clone), 'remote', 'add', 'origin', 'git@github.com:someone/adapter.git'],
                       check=True)
        assert data(ws, 'subtask', 'pr', 'bridge', 's1', 'adapter#5')['prs'][0]['ref'] == 'someone/adapter#5'
        code, _, err = ws('subtask', 'pr', 'bridge', 's1', 'nowhere#5')
        assert code == 1 and 'no origin on GitHub in src/nowhere' in err

    def it_refuses_another_fork_a_bad_name_and_a_subtask_not_started(ws, root, gh):  # noqa: F811
        started(ws)
        give(root, 's2', fork='robots-sim:s2')
        code, _, err = ws('subtask', 'pr', 'bridge', 's2', 'someone/adapter#5', session='f-1')
        assert code == 1 and 'only its fork or the lead' in err
        assert 'is not <owner>/<name>#<n>' in ws('subtask', 'pr', 'bridge', 's1', 'five')[2]
        give(root, 's2', status='proposed')
        assert 's2 is proposed' in ws('subtask', 'pr', 'bridge', 's2', 'someone/adapter#5')[2]

    def it_removes_them_with_an_empty_name(ws, gh):  # noqa: F811
        started(ws)
        gh('someone/adapter#5', 'OPEN')
        ws('subtask', 'pr', 'bridge', 's1', 'someone/adapter#5')
        assert data(ws, 'subtask', 'pr', 'bridge', 's1', '')['prs'] == []


def describe_subtask_done():
    def it_refuses_while_the_pr_is_open_then_takes_it_merged(ws, root, gh):  # noqa: F811
        started(ws)
        gh('someone/adapter#5', 'OPEN')
        ws('subtask', 'pr', 'bridge', 's1', 'someone/adapter#5')
        code, _, err = ws('subtask', 'done', 'bridge', 's1')
        assert code == 1 and 's1 waits for its PR to be merged: someone/adapter#5' in err
        assert fields_of(task_dir(root) / 'subtasks' / 's1.md')['status'] == 'active'
        gh('someone/adapter#5', 'MERGED')
        done = data(ws, 'subtask', 'done', 'bridge', 's1')
        assert done['status'] == 'done' and done['prs'][0]['state'] == 'merged'

    def it_refuses_when_gh_does_not_say_and_gives_its_reason(ws, gh):  # noqa: F811
        started(ws)
        ws('subtask', 'pr', 'bridge', 's1', 'someone/adapter#5')
        code, _, err = ws('subtask', 'done', 'bridge', 's1')
        assert code == 1 and 'someone/adapter#5 could not be read: could not resolve' in err

    def it_takes_a_pr_closed_without_a_merge(ws, gh):  # noqa: F811
        started(ws)
        gh('someone/adapter#5', 'CLOSED')
        ws('subtask', 'pr', 'bridge', 's1', 'someone/adapter#5')
        assert data(ws, 'subtask', 'done', 'bridge', 's1')['status'] == 'done'

    def it_never_runs_gh_for_a_subtask_without_a_pr(ws, gh):  # noqa: F811
        started(ws)
        assert data(ws, 'subtask', 'done', 'bridge', 's1')['status'] == 'done'
        assert gh.calls() == []


def describe_g3():
    def it_makes_the_task_merging_while_a_pr_is_open(ws, root, gh, sent):  # noqa: F811
        started(ws)
        set_lead(root)
        gh('someone/adapter#5', 'OPEN')
        ws('subtask', 'pr', 'bridge', 's1', 'someone/adapter#5')
        code, out, _ = approve_g3(ws)
        assert code == 0 and 'done once these PRs are merged: someone/adapter#5 (s1)' in out
        assert status(root) == 'merging'
        to, text = sent[-1]
        assert to == 'robots-sim:lead' and 'The task is merging' in text and 'no PR recorded' in text and 's2' in text

    def it_makes_the_task_done_with_no_pr_open(ws, root, gh):  # noqa: F811
        started(ws)
        gh('someone/adapter#5', 'OPEN')
        ws('subtask', 'pr', 'bridge', 's1', 'someone/adapter#5')
        gh('someone/adapter#5', 'MERGED')   # merged since it was recorded: G3 reads it again
        approve_g3(ws)
        assert status(root) == 'done' and data(ws, 'list')['tasks'][0]['done']

    def it_leaves_a_parked_subtasks_pr_out(ws, root, gh):  # noqa: F811
        started(ws)
        gh('someone/adapter#5', 'OPEN')
        ws('subtask', 'pr', 'bridge', 's1', 'someone/adapter#5')
        ws('subtask', 'park', 'bridge', 's1')
        approve_g3(ws)
        assert status(root) == 'done'


def describe_merging():
    @pytest.fixture
    def merging(ws, root, gh, sent):  # noqa: F811
        started(ws)
        set_lead(root)
        for n, sid in ((5, 's1'), (6, 's2')):
            gh(f'someone/adapter#{n}', 'OPEN')
            ws('subtask', 'pr', 'bridge', sid, f'someone/adapter#{n}')
        give(root, 's1', fork='robots-sim:s1')
        approve_g3(ws)
        sent.clear()
        return root

    def it_is_done_once_the_last_pr_is_merged(ws, merging, gh, sent):  # noqa: F811
        gh('someone/adapter#5', 'MERGED')
        assert data(ws, 'prs', 'bridge')['prs_open'] == [{'subtask': 's2', 'ref': 'someone/adapter#6'}]
        assert status(merging) == 'merging'
        assert [to for to, _ in sent] == ['robots-sim:s1'] and 'the PR of your subtask s1 is merged' in sent[0][1]
        gh('someone/adapter#6', 'MERGED')
        code, out, _ = ws('prs', 'bridge')
        assert code == 0 and 'task renderer/bridge: done' in out and status(merging) == 'done'
        assert sent[-1][0] == 'robots-sim:lead' and 'the task is done' in sent[-1][1]

    def it_tells_a_fork_once_and_never_reads_a_merged_pr_again(ws, merging, gh, sent):  # noqa: F811
        gh('someone/adapter#5', 'MERGED')
        ws('prs', 'bridge')
        before = len(gh.calls())
        ws('prs', 'bridge')
        assert len(sent) == 1 and gh.calls()[before:] == ['someone/adapter#6']

    def it_is_done_with_the_last_subtask_marked_done(ws, merging, gh):  # noqa: F811
        gh('someone/adapter#5', 'MERGED')
        gh('someone/adapter#6', 'MERGED')
        ws('subtask', 'done', 'bridge', 's1')
        assert status(merging) == 'merging'
        assert 'task renderer/bridge: done' in ws('subtask', 'done', 'bridge', 's2')[1]
        assert status(merging) == 'done'

    def it_stays_merging_while_gh_fails(ws, merging, tmp_path):  # noqa: F811
        (tmp_path / 'bin' / 'gh').write_text('#!/bin/sh\necho offline >&2\nexit 1\n')
        code, _, err = ws('prs', 'bridge')
        assert code == 0 and 'could not be read: offline' in err and status(merging) == 'merging'


def describe_show():
    def it_lists_the_prs_still_open_as_gh_says_now_and_writes_nothing(ws, root, gh):  # noqa: F811
        started(ws)
        gh('someone/adapter#5', 'OPEN')
        gh('someone/adapter#6', 'OPEN')
        ws('subtask', 'pr', 'bridge', 's1', 'someone/adapter#5')
        ws('subtask', 'pr', 'bridge', 's2', 'someone/adapter#6')
        approve_g3(ws)
        gh('someone/adapter#5', 'MERGED')
        out = ws('show', 'bridge')[1]
        assert 'PRs still open:\n  s2  someone/adapter#6\n' in out and 'PR someone/adapter#5 merged' in out
        assert fields_of(task_dir(root) / 'subtasks' / 's1.md')['prs'][0]['state'] == 'open'
        gh('someone/adapter#6', 'MERGED')
        assert 'ws task prs renderer/bridge marks the task done' in ws('show', 'bridge')[1]
        assert status(root) == 'merging'

    def it_gives_a_tool_the_states_recorded_without_running_gh(ws, gh):  # noqa: F811
        started(ws)
        gh('someone/adapter#5', 'OPEN')
        ws('subtask', 'pr', 'bridge', 's1', 'someone/adapter#5')
        before = gh.calls()
        shown = json.loads(ws('show', 'bridge', '--json')[1])
        assert shown['task']['prs_open'] == [{'subtask': 's1', 'ref': 'someone/adapter#5'}]
        assert shown['subtasks'][0]['prs'] == [{'ref': 'someone/adapter#5', 'state': 'open'}]
        assert gh.calls() == before
