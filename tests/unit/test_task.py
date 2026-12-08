"""ws.task: every `ws task` command on a made-up workspace, its files and its JSON."""
import json
import threading

import pytest

from ws.claude import registry, sessions
from ws.context import Context
from ws.lib import frontmatter
from ws.task import TaskError, cli, store
from ws.task.store import Task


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
                                     'task': 'renderer/bridge', 'subtask': 's1'}}},
                  root / '.claude' / 'sessions.json')
    monkeypatch.setattr(sessions, 'running', lambda place: {})
    return root


@pytest.fixture
def ws(root, capsys):
    """Runs `ws task <args>`: (exit code, stdout, stderr); `session=` runs it as that session."""
    def run(*args, session=None):
        environ = {'HOME': str(root.parent.parent), 'WS_HOME': str(root.parent)}
        if session:
            environ['CLAUDE_CODE_SESSION_ID'] = session
        code = cli.main(Context.from_environ(environ, target=str(root)), list(args))
        out, err = capsys.readouterr()
        return code, out, err
    return run


def data(ws, *args, **given):
    code, out, err = ws(*args, '--json', **given)
    assert code == 0, err
    return json.loads(out)


def task_dir(root):
    return root / 'tasks' / 'renderer' / 'bridge'


def fields_of(path):
    return frontmatter.read(path.read_text())[0]


def started(ws):
    """A task past G0 and G1, with the subtasks s1 and s2 active."""
    ws('new', 'bridge', '--package', 'renderer', '--goal', 'Expose the lidar', '--accept', 'lidar reaches',
       '--accept', 'under 5 ms')
    ws('inbox', 'add', 'bridge', '--type', 'gate', '--gate', 'G0', '--title', 'the spec')
    ws('inbox', 'approve', 'bridge', 'i1')
    ws('subtask', 'propose', 'bridge', '--title', 'adapter', '--why', 'the framework side', '--paths', 'src/a/**')
    ws('subtask', 'propose', 'bridge', '--title', 'endpoint', '--why', 'the device side', '--paths', 'src/b/**')
    ws('inbox', 'add', 'bridge', '--type', 'gate', '--gate', 'G1', '--title', 'the split', '--refs', 's1', 's2')
    ws('inbox', 'approve', 'bridge', 'i4')


def describe_new():
    def it_writes_task_md_with_the_gates_pending(ws, root):
        task = data(ws, 'new', 'bridge', '--package', 'renderer', '--goal', 'Expose the lidar', '--accept', 'reaches')
        assert task['version'] == 1 and task['id'] == 'renderer/bridge' and task['status'] == 'spec'
        assert task['next_gate'] == 'G0' and set(task['gates']) == {'G0', 'G1', 'G2', 'G3'}
        written = fields_of(task_dir(root) / 'task.md')
        assert written['kind'] == 'task' and written['acceptance'] == [{'id': 'a1', 'text': 'reaches'}]
        assert written['gates']['G2'] == {'name': 'contracts', 'status': 'pending', 'item': None, 'at': None}

    def it_refuses_a_task_that_exists_and_a_bad_name(ws):
        ws('new', 'bridge', '--package', 'renderer', '--goal', 'g')
        code, _, err = ws('new', 'bridge', '--package', 'renderer', '--goal', 'g')
        assert code == 1 and 'exists' in err
        assert ws('new', 'Bad Name', '--package', 'renderer', '--goal', 'g')[0] == 1

    def it_follows_the_roles_path(ws, root):
        (root / '.ws' / 'config').write_text('[workspace]\n\tname = robots-sim\n[role "task"]\n'
                                             '\tpath = work/<package>/<name>/\n')
        ws('new', 'bridge', '--package', 'renderer', '--goal', 'g')
        assert (root / 'work' / 'renderer' / 'bridge' / 'task.md').is_file()
        assert data(ws, 'list')['tasks'][0]['id'] == 'renderer/bridge'

    def it_needs_the_package_and_the_goal(ws):
        assert ws('new', 'bridge')[0] == 2


def describe_list_and_show():
    def it_lists_with_counts_and_open_items(ws):
        started(ws)
        ws('new', 'other', '--package', 'renderer', '--goal', 'g')
        tasks = data(ws, 'list')['tasks']
        assert [t['id'] for t in tasks] == ['renderer/bridge', 'renderer/other']
        bridge = tasks[0]
        assert bridge['status'] == 'active' and bridge['next_gate'] == 'G2'
        assert bridge['subtasks'] == {'proposed': 0, 'active': 2, 'done': 0, 'parked': 0}
        assert bridge['gates']['G1']['item'] == 'i4' and bridge['gates']['G1']['at']

    def it_shows_everything_of_a_task(ws, root):
        started(ws)
        (task_dir(root) / 'contracts').mkdir()
        (task_dir(root) / 'contracts' / 'Lidar.idl.md').write_text('# Lidar\n')
        shown = data(ws, 'show', 'renderer/bridge')
        assert shown['version'] == 1 and shown['task']['acceptance'][1] == {'id': 'a2', 'text': 'under 5 ms'}
        assert shown['task']['body'].startswith('# bridge')
        assert shown['plan'] == {'path': str(task_dir(root) / 'plan.md'), 'exists': False}
        assert shown['contracts'] == [{'name': 'Lidar.idl', 'path': str(task_dir(root) / 'contracts' / 'Lidar.idl.md'),
                                       'frozen': False}]
        s1 = shown['subtasks'][0]
        assert s1['id'] == 's1' and s1['status'] == 'active' and s1['paths'] == ['src/a/**'] and s1['session'] is None
        assert [i['id'] for i in shown['inbox']] == ['i1', 'i2', 'i3', 'i4']
        assert shown['decisions'] == [] and shown['reviews'] == []

    def it_finds_a_task_by_its_name_alone_unless_two_share_it(ws):
        ws('new', 'bridge', '--package', 'renderer', '--goal', 'g')
        assert ws('show', 'bridge')[0] == 0
        ws('new', 'bridge', '--package', 'lidar', '--goal', 'g')
        code, _, err = ws('show', 'bridge')
        assert code == 1 and 'renderer/bridge' in err and 'lidar/bridge' in err
        assert ws('show', 'nope')[0] == 1

    def it_reads_a_review_and_the_session_of_a_fork(ws, root, monkeypatch):
        started(ws)
        store.write(task_dir(root) / 'subtasks' / 's1.md', {**fields_of(task_dir(root) / 'subtasks' / 's1.md'),
                                                             'fork': 'robots-sim:s1'}, '## Handoff notes\n\nhalf\n',
                    store.SUBTASK_FIELDS)
        (task_dir(root) / 'reviews').mkdir()
        store.write(task_dir(root) / 'reviews' / 'r1.md', {'kind': 'review', 'item': 'i5', 'subtask': 's1',
                                                           'verdict': 'pass', 'criteria': [{'id': 'a1', 'met': True}],
                                                           'findings': []}, 'ok\n', ())
        ws('inbox', 'add', 'bridge', '--type', 'contract', '--title', 'a field', '--blocks', 's1',
           '--evidence', 'reviews/r1.md')
        monkeypatch.setattr(sessions, 'running', lambda place: {'f-1': {'status': 'idle'}})
        shown = data(ws, 'show', 'bridge')
        assert shown['subtasks'][0]['session'] == {'id': 'f-1', 'state': 'idle'}
        assert shown['subtasks'][0]['notes'] == 'half'
        assert shown['reviews'][0]['verdict'] == 'pass'
        item = shown['inbox'][-1]
        assert item['review'] == {'id': 'r1', 'verdict': 'pass', 'findings': [], 'criteria': [{'id': 'a1', 'met': True}]}
        assert item['blocked_count'] == 1 and item['diff'] is None


def describe_close():
    def it_closes_once(ws):
        ws('new', 'bridge', '--package', 'renderer', '--goal', 'g')
        assert data(ws, 'close', 'bridge', '--reason', 'dropped')['status'] == 'closed'
        assert ws('close', 'bridge')[0] == 1


def describe_subtasks():
    def it_proposes_with_an_item_that_decides_it(ws, root):
        ws('new', 'bridge', '--package', 'renderer', '--goal', 'g')
        sub = data(ws, 'subtask', 'propose', 'bridge', '--title', 'adapter', '--why', 'needed')
        assert sub['id'] == 's1' and sub['status'] == 'proposed' and sub['item'] == 'i1'
        item = fields_of(task_dir(root) / 'inbox' / 'i1.md')
        assert item['type'] == 'subtask-proposal' and item['refs'] == ['s1'] and item['from'] is None

    def it_takes_the_proposing_forks_subtask_as_parent_and_its_bounds(ws, root):
        started(ws)
        sub = data(ws, 'subtask', 'propose', 'bridge', '--title', 'a type', '--why', 'a contract', session='f-1')
        assert sub['parent'] == 's1' and sub['paths'] == ['src/a/**'] and sub['proposed_by'] == 'robots-sim:s1'
        item = fields_of(task_dir(root) / 'inbox' / f"{sub['item']}.md")
        assert item['from'] == 'robots-sim:s1' and item['blocks'] == ['s1']

    def it_approves_parks_and_closes_the_proposal_with_it(ws, root):
        ws('new', 'bridge', '--package', 'renderer', '--goal', 'g')
        ws('subtask', 'propose', 'bridge', '--title', 'adapter', '--why', 'needed')
        assert data(ws, 'subtask', 'approve', 'bridge', 's1', '--note', 'go')['status'] == 'active'
        assert fields_of(task_dir(root) / 'inbox' / 'i1.md')['status'] == 'approved'
        assert data(ws, 'subtask', 'park', 'bridge', 's1')['status'] == 'parked'
        assert ws('subtask', 'park', 'bridge', 's1')[0] == 1
        assert ws('subtask', 'approve', 'bridge', 's9')[0] == 1

    def it_lets_only_its_fork_or_the_lead_finish_it(ws, root):
        started(ws)
        sub = task_dir(root) / 'subtasks' / 's2.md'
        fields, body = frontmatter.read(sub.read_text())
        store.write(sub, {**fields, 'fork': 'robots-sim:s2'}, body, store.SUBTASK_FIELDS)
        code, _, err = ws('subtask', 'done', 'bridge', 's2', session='f-1')
        assert code == 1 and 'only its fork' in err
        assert data(ws, 'subtask', 'done', 'bridge', 's2')['status'] == 'done'
        assert ws('subtask', 'done', 'bridge', 's2')[0] == 1

    def it_gives_two_writers_at_once_two_numbers(ws, root):
        ws('new', 'bridge', '--package', 'renderer', '--goal', 'g')
        task = Task(None, 'renderer', 'bridge', task_dir(root))
        ids, errors = [], []

        def take():
            try:
                ids.append(store.new_file(task, 's')[0])
            except Exception as error:  # noqa: BLE001
                errors.append(error)
        threads = [threading.Thread(target=take) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert not errors and sorted(ids, key=store.number) == [f's{n}' for n in range(1, 9)]


def describe_decisions():
    def it_adds_a_decision_taken(ws, root):
        started(ws)
        decision = data(ws, 'decision', 'add', 'bridge', '--title', 'run at 200 Hz', '--subtask', 's1')
        assert decision['id'] == 'd1' and decision['status'] == 'taken' and decision['subtask'] == 's1'
        assert (task_dir(root) / 'decisions' / 'd1.md').is_file()
        assert ws('decision', 'add', 'bridge', '--title', 'x', '--subtask', 's9')[0] == 1


def describe_inbox():
    def it_sorts_gates_first_then_by_what_they_block_then_by_age(ws):
        started(ws)
        ws('subtask', 'propose', 'bridge', '--title', 'small', '--why', 'w')                       # i5, blocks 0
        ws('inbox', 'add', 'bridge', '--type', 'contract', '--title', 'big', '--blocks', 's1', 's2')  # i6, blocks 2
        ws('inbox', 'add', 'bridge', '--type', 'gate', '--gate', 'G2', '--title', 'contracts')       # i7
        items = data(ws, 'inbox', 'list')['items']
        assert [i['id'] for i in items] == ['i7', 'i6', 'i5']
        assert items[1]['blocked_count'] == 2 and items[0]['task'] == 'renderer/bridge'

    def it_refuses_a_bad_item(ws):
        started(ws)
        assert ws('inbox', 'add', 'bridge', '--type', 'gate', '--title', 't')[0] == 1  # no --gate
        assert ws('inbox', 'add', 'bridge', '--type', 'contract', '--gate', 'G2', '--title', 't')[0] == 1
        assert ws('inbox', 'add', 'bridge', '--type', 'gate', '--gate', 'G1', '--title', 't')[0] == 1  # approved
        assert ws('inbox', 'add', 'bridge', '--type', 'contract', '--title', 't', '--refs', 's9')[0] == 1
        assert ws('inbox', 'add', 'bridge', '--type', 'decision-batch', '--title', 't', '--refs', 's1')[0] == 1
        assert ws('inbox', 'add', 'bridge', '--type', 'nope', '--title', 't')[0] == 2

    def it_approves_a_gate_once_and_moves_the_task(ws, root):
        ws('new', 'bridge', '--package', 'renderer', '--goal', 'g')
        ws('inbox', 'add', 'bridge', '--type', 'gate', '--gate', 'G0', '--title', 'spec')
        code, out, err = ws('inbox', 'approve', 'bridge', 'i1')
        assert code == 0 and 'G0 approved' in out and 'no lead' in err
        assert fields_of(task_dir(root) / 'task.md')['status'] == 'active'
        assert ws('inbox', 'approve', 'bridge', 'i1')[0] == 1

    def it_settles_the_proposals_a_g1_decides(ws, root):
        started(ws)
        for iid in ('i2', 'i3'):
            item = fields_of(task_dir(root) / 'inbox' / f'{iid}.md')
            assert item['status'] == 'approved' and item['note'] == 'decided by i4'

    def it_asks_changes_with_a_note_and_a_new_item_supersedes(ws, root):
        ws('new', 'bridge', '--package', 'renderer', '--goal', 'g')
        ws('inbox', 'add', 'bridge', '--type', 'gate', '--gate', 'G0', '--title', 'spec')
        assert ws('inbox', 'changes', 'bridge', 'i1')[0] == 2
        assert data(ws, 'inbox', 'changes', 'bridge', 'i1', '--note', 'say the rate')['status'] == 'changes'
        assert fields_of(task_dir(root) / 'task.md')['gates']['G0']['status'] == 'changes'
        item = data(ws, 'inbox', 'add', 'bridge', '--type', 'gate', '--gate', 'G0', '--title', 'spec 2',
                    '--supersedes', 'i1')
        assert item['supersedes'] == 'i1'
        assert fields_of(task_dir(root) / 'task.md')['gates']['G0'] == {'name': 'spec', 'status': 'open', 'item': 'i2',
                                                                       'at': None}

    def it_parks_a_proposal_and_its_subtask(ws, root):
        ws('new', 'bridge', '--package', 'renderer', '--goal', 'g')
        ws('subtask', 'propose', 'bridge', '--title', 'x', '--why', 'w')
        assert data(ws, 'inbox', 'park', 'bridge', 'i1')['status'] == 'parked'
        assert fields_of(task_dir(root) / 'subtasks' / 's1.md')['status'] == 'parked'

    def it_vetoes_decisions_of_a_batch_only(ws, root):
        started(ws)
        ws('decision', 'add', 'bridge', '--title', 'a')
        ws('decision', 'add', 'bridge', '--title', 'b')
        ws('inbox', 'add', 'bridge', '--type', 'decision-batch', '--title', 'two', '--refs', 'd1', 'd2')
        assert ws('inbox', 'approve', 'bridge', 'i5', '--veto', 'd3')[0] == 1
        item = data(ws, 'inbox', 'approve', 'bridge', 'i5', '--veto', 'd2')
        assert item['vetoed'] == ['d2']
        assert [d['status'] for d in data(ws, 'show', 'bridge')['decisions']] == ['taken', 'vetoed']

    def it_sends_the_lead_a_request(ws, root):
        started(ws)
        fields, body = frontmatter.read((task_dir(root) / 'task.md').read_text())
        store.write(task_dir(root) / 'task.md', {**fields, 'lead': 'robots-sim:lead'}, body, store.TASK_FIELDS)
        ws('subtask', 'propose', 'bridge', '--title', 'x', '--why', 'w', session='f-1')
        code, out, err = ws('inbox', 'approve', 'bridge', 'i5', '--note', 'fine')
        assert code == 0 and 'request' in out and not err
        [request] = list((root / '.ws' / 'agents' / 'requests' / 'robots-sim--lead').glob('*.md'))
        text = request.read_text()
        assert 'i5' in text and 'approved' in text and 'Note: fine' in text and 'Subtasks now active: s3.' in text

    def it_still_succeeds_when_the_lead_is_unknown(ws, root):
        started(ws)
        fields, body = frontmatter.read((task_dir(root) / 'task.md').read_text())
        store.write(task_dir(root) / 'task.md', {**fields, 'lead': 'robots-sim:gone'}, body, store.TASK_FIELDS)
        ws('subtask', 'propose', 'bridge', '--title', 'x', '--why', 'w')
        code, _, err = ws('inbox', 'park', 'bridge', 'i5')
        assert code == 0 and 'got no request' in err


def describe_outside_a_workspace():
    def it_refuses(tmp_path, capsys):
        assert cli.main(Context.from_environ({'HOME': str(tmp_path)}), ['list']) == 1
        assert 'no active workspace' in capsys.readouterr().err

    def it_raises_task_errors_for_a_missing_task(root):
        from ws.claude.place import Place
        place = Place(Context.from_environ({'HOME': str(root)}, target=str(root)), root)
        with pytest.raises(TaskError):
            store.find(place, 'renderer/none')


def describe_reviews():
    def it_writes_a_review_as_one_line_json_and_attaches_it_to_an_item(ws, root):
        started(ws)
        ws('inbox', 'add', 'bridge', '--type', 'gate', '--gate', 'G3', '--title', 'integration')    # i5
        finding = '{"severity": "high", "file": "src/a/x.py", "issue": "off by one", "confirmed": true}'
        review = data(ws, 'review', 'add', 'bridge', '--subtask', 's1', '--range', 'src/a@abc..def', '--verdict',
                      'changes', '--criterion', 'a1=met', '--criterion', 'a2=unknown', '--finding', finding,
                      '--item', 'i5', '--text', 'The loop skips the last point.')
        assert review['id'] == 'r1' and review['verdict'] == 'changes' and review['item'] == 'i5'
        assert review['criteria'] == [{'id': 'a1', 'met': True}, {'id': 'a2', 'met': None}]
        written = (task_dir(root) / 'reviews' / 'r1.md').read_text()
        assert 'criteria: [{"id": "a1", "met": true}' in written and 'The loop skips the last point.' in written
        assert fields_of(task_dir(root) / 'inbox' / 'i5.md')['evidence'] == ['reviews/r1.md']
        shown = data(ws, 'show', 'bridge')
        assert shown['reviews'][0]['findings'][0]['issue'] == 'off by one'
        item = next(i for i in shown['inbox'] if i['id'] == 'i5')
        assert item['review']['id'] == 'r1' and item['review']['criteria'][0] == {'id': 'a1', 'met': True}

    def it_refuses_what_a_review_cannot_say(ws):
        started(ws)
        base = ('review', 'add', 'bridge', '--subtask', 's1', '--range', 'abc..def')
        high = '{"severity": "high", "file": "f", "issue": "i", "confirmed": true}'
        assert ws(*base, '--verdict', 'pass', '--finding', high)[0] == 1           # a confirmed high cannot pass
        assert ws(*base, '--verdict', 'pass', '--criterion', 'a9=met')[0] == 1     # not a criterion of task.md
        assert ws(*base, '--verdict', 'pass', '--criterion', 'a1=yes')[0] == 1
        assert ws(*base, '--verdict', 'pass', '--finding', '{severity: high}')[0] == 1   # YAML, not JSON
        assert ws(*base, '--verdict', 'pass', '--item', 'i99')[0] == 1
        assert ws('review', 'add', 'bridge', '--subtask', 's9', '--range', 'a..b', '--verdict', 'pass')[0] == 1
        assert ws('review', 'add', 'bridge', '--subtask', 's1', '--range', 'abc', '--verdict', 'pass')[0] == 1
        assert ws(*base, '--verdict', 'maybe')[0] == 2
        assert ws(*base, '--verdict', 'pass')[0] == 0


def describe_subtask_tests():
    def it_keeps_a_test_command_and_passes_it_to_proposals_grown_from_it(ws, root):
        started(ws)
        assert data(ws, 'subtask', 'propose', 'bridge', '--title', 'x', '--why', 'w', '--paths',
                    'src/c/**', '--test', 'pytest src/c')['test'] == 'pytest src/c'
        child = data(ws, 'subtask', 'propose', 'bridge', '--title', 'y', '--why', 'w', '--parent', 's3')
        assert child['test'] == 'pytest src/c' and child['paths'] == ['src/c/**']
        assert data(ws, 'subtask', 'approve', 'bridge', 's4', '--test', 'make -C src/c test')['test'] == \
            'make -C src/c test'
        assert fields_of(task_dir(root) / 'subtasks' / 's4.md')['test'] == 'make -C src/c test'
        assert ws('subtask', 'propose', 'bridge', '--title', 'z', '--why', 'w', '--test', ' ')[0] == 1
