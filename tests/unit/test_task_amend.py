"""ws.task's amendments on a made-up workspace: an item answered with changes superseded by a new one
(`ws task inbox add --supersedes`)."""
from ws.claude import registry

from test_task import data, fields_of, root, started, task_dir, ws  # noqa: F401 (fixtures)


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
