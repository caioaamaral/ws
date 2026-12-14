"""ws.task's amendments on a made-up workspace: the acceptance criteria changed by the user (`ws task criterion`)
and an item answered with changes superseded by a new one (`ws task inbox add --supersedes`)."""
from ws.claude import registry
from ws.lib import frontmatter
from ws.task import store

from test_task import data, fields_of, root, started, task_dir, ws  # noqa: F401 (fixtures)


def with_lead(root):
    path = task_dir(root) / 'task.md'
    fields, body = frontmatter.read(path.read_text())
    store.write(path, {**fields, 'lead': 'robots-sim:lead'}, body, store.TASK_FIELDS)


def requests_of(root, name):
    folder = root / '.ws' / 'agents' / 'requests' / name.replace(':', '--')
    return [p.read_text() for p in sorted(folder.glob('*.md'))]


def describe_criterion():
    def it_adds_sets_and_drops_never_giving_an_id_twice(ws, root):
        started(ws)
        added = data(ws, 'criterion', 'add', 'bridge', 'the points carry their time')
        assert added['criterion'] == {'id': 'a3', 'text': 'the points carry their time'}
        assert data(ws, 'criterion', 'set', 'bridge', 'a2', 'under 2 ms')['criterion'] == {'id': 'a2',
                                                                                            'text': 'under 2 ms'}
        dropped = data(ws, 'criterion', 'drop', 'bridge', 'a3')
        assert [c['id'] for c in dropped['acceptance']] == ['a1', 'a2']
        assert data(ws, 'criterion', 'add', 'bridge', 'one more')['criterion']['id'] == 'a4'
        held = fields_of(task_dir(root) / 'task.md')['acceptance']
        assert [c['id'] for c in held] == ['a1', 'a2', 'a3', 'a4'] and held[2]['dropped']
        shown = data(ws, 'show', 'bridge')['task']['acceptance']
        assert shown == [{'id': 'a1', 'text': 'lidar reaches'}, {'id': 'a2', 'text': 'under 2 ms'},
                         {'id': 'a4', 'text': 'one more'}]
        code, _, err = ws('review', 'add', 'bridge', '--subtask', 's1', '--range', 'a..b', '--verdict', 'pass',
                          '--criterion', 'a3=met')
        assert code == 1 and 'a1, a2, a4' in err

    def it_refuses_what_it_cannot_change(ws, root):
        started(ws)
        assert ws('criterion', 'set', 'bridge', 'a9', 'x')[0] == 1
        assert ws('criterion', 'drop', 'bridge', 'x1')[0] == 1
        assert ws('criterion', 'add', 'bridge', ' ')[0] == 1
        assert ws('criterion', 'add', 'bridge', 'two\nlines')[0] == 1
        ws('criterion', 'drop', 'bridge', 'a2')
        assert ws('criterion', 'drop', 'bridge', 'a2')[0] == 1          # dropped once
        assert ws('criterion', 'set', 'bridge', 'a2', 'back')[0] == 1
        ws('close', 'bridge')
        assert ws('criterion', 'add', 'bridge', 'late')[0] == 1

    def it_refuses_a_fork_on_the_task_and_says_how_to_propose(ws, root):
        started(ws)
        for session in ('f-lead', 'f-1'):
            code, _, err = ws('criterion', 'add', 'bridge', 'x', session=session)
            assert code == 1 and '--type criterion' in err
        assert len(fields_of(task_dir(root) / 'task.md')['acceptance']) == 2

    def it_tells_the_lead(ws, root):
        started(ws)
        with_lead(root)
        code, out, err = ws('criterion', 'set', 'bridge', 'a1', 'the lidar reaches the view')
        assert code == 0 and 'request' in out and not err
        [text] = requests_of(root, 'robots-sim:lead')
        assert 'a1 now says: "the lidar reaches the view"' in text

    def it_applies_a_criterion_item_and_approves_it(ws, root):
        started(ws)
        with_lead(root)
        item = data(ws, 'inbox', 'add', 'bridge', '--type', 'criterion', '--title', 'tighter latency', '--refs',
                    'a2', '--text', 'a2 should say under 2 ms: the view drops frames past it', session='f-lead')
        assert item['type'] == 'criterion' and item['refs'] == ['a2']
        assert ws('inbox', 'add', 'bridge', '--type', 'criterion', '--title', 't', '--refs', 'a7')[0] == 1
        code, out, _ = ws('criterion', 'set', 'bridge', 'a2', 'under 2 ms', '--item', item['id'])
        assert code == 0 and f"item {item['id']} of renderer/bridge: approved" in out
        answered = fields_of(task_dir(root) / 'inbox' / f"{item['id']}.md")
        assert answered['status'] == 'approved' and answered['note'] == 'applied: a2 now says'
        [text] = requests_of(root, 'robots-sim:lead')
        assert 'applied: a2 now says' in text
        assert ws('criterion', 'add', 'bridge', 'x', '--item', item['id'])[0] == 1     # answered already
        assert ws('criterion', 'add', 'bridge', 'x', '--item', 'i1')[0] == 1           # a gate, not a criterion item


def describe_supersedes():
    def it_reopens_a_gate_and_marks_the_old_item(ws, root):
        ws('new', 'bridge', '--package', 'renderer', '--goal', 'g')
        ws('inbox', 'add', 'bridge', '--type', 'gate', '--gate', 'G0', '--title', 'spec')
        ws('inbox', 'changes', 'bridge', 'i1', '--note', 'say the rate')
        code, _, err = ws('inbox', 'add', 'bridge', '--type', 'gate', '--gate', 'G0', '--title', 'spec 2')
        assert code == 1 and '--supersedes i1' in err
        code, out, _ = ws('inbox', 'add', 'bridge', '--type', 'gate', '--gate', 'G0', '--title', 'spec 2',
                          '--supersedes', 'i1')
        assert code == 0 and 'supersedes i1' in out
        old = fields_of(task_dir(root) / 'inbox' / 'i1.md')
        assert old['status'] == 'changes' and old['superseded_by'] == 'i2'
        assert fields_of(task_dir(root) / 'task.md')['gates']['G0']['item'] == 'i2'
        assert ws('inbox', 'approve', 'bridge', 'i2')[0] == 0
        assert fields_of(task_dir(root) / 'task.md')['gates']['G0']['status'] == 'approved'

    def it_lists_an_item_with_the_lead_until_it_is_superseded(ws, root):
        started(ws)
        ws('inbox', 'add', 'bridge', '--type', 'contract', '--title', 'the reader', '--blocks', 's1')   # i5
        ws('inbox', 'add', 'bridge', '--type', 'gate', '--gate', 'G2', '--title', 'contracts')         # i6
        ws('inbox', 'changes', 'bridge', 'i5', '--note', 'name the units')
        items = data(ws, 'inbox', 'list')['items']
        assert [(i['id'], i['status'], i['with_lead']) for i in items] == [('i6', 'open', False),
                                                                           ('i5', 'changes', True)]
        code, out, _ = ws('inbox', 'list')
        assert 'i5  changes  contract' in out and out.rstrip().endswith('(with the lead)')
        assert data(ws, 'list')['tasks'][0]['inbox_with_lead'] == 1
        new = data(ws, 'inbox', 'add', 'bridge', '--type', 'contract', '--title', 'the reader, in m',
                    '--blocks', 's1', '--supersedes', 'i5')
        assert new['supersedes'] == 'i5'
        assert [i['id'] for i in data(ws, 'inbox', 'list')['items']] == ['i6', new['id']]
        old = next(i for i in data(ws, 'show', 'bridge')['inbox'] if i['id'] == 'i5')
        assert old['superseded_by'] == new['id'] and old['with_lead'] is False and old['status'] == 'changes'

    def it_refuses_a_wrong_supersede(ws, root):
        started(ws)
        ws('inbox', 'add', 'bridge', '--type', 'contract', '--title', 'c')                    # i5
        assert ws('inbox', 'add', 'bridge', '--type', 'contract', '--title', 'c2', '--supersedes', 'i5')[0] == 1
        ws('inbox', 'changes', 'bridge', 'i5', '--note', 'n')
        code, _, err = ws('inbox', 'add', 'bridge', '--type', 'gate', '--gate', 'G2', '--title', 'g',
                          '--supersedes', 'i5')
        assert code == 1 and 'is a contract item' in err
        ws('inbox', 'add', 'bridge', '--type', 'contract', '--title', 'c2', '--supersedes', 'i5')
        code, _, err = ws('inbox', 'add', 'bridge', '--type', 'contract', '--title', 'c3', '--supersedes', 'i5')
        assert code == 1 and 'superseded by i6 already' in err

    def it_shows_the_lead_what_it_owes(ws, root):
        from ws.claude.place import Place
        from ws.context import Context
        from ws.task import session
        started(ws)
        ws('inbox', 'add', 'bridge', '--type', 'contract', '--title', 'the reader')            # i5
        ws('inbox', 'changes', 'bridge', 'i5', '--note', 'units')
        place = Place(Context.from_environ({'HOME': str(root)}, target=str(root)), root)
        found = registry.load(root / '.claude' / 'sessions.json')
        assert 'i5  changes  contract' in session.start_context(place, 'f-lead', found)
        assert 'i5' not in session.start_context(place, 'f-1', found)
