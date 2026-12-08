"""`ws claude fork --task`: the subtask's bounds, the registry entry, the task files, the environment, a handoff
written from inside a session, and `list --json`."""
import json
import types

import pytest

from ws.claude import fork, listing, registry, sessions
from ws.claude.place import ClaudeError, Place
from ws.context import Context
from ws.lib import frontmatter
from ws.task import actions, store


@pytest.fixture
def place(tmp_path, monkeypatch):
    root = tmp_path / 'robots-sim'
    (root / '.ws').mkdir(parents=True)
    (root / '.claude').mkdir()
    (root / '.ws' / 'config').write_text('[workspace]\n\tname = robots-sim\n[claude]\n\tchannel = false\n')
    registry.save({'entrypoints': {'robots-sim': {'id': 'e-1', 'scope': 'workspace'}}, 'forks': {}},
                  root / '.claude' / 'sessions.json')
    monkeypatch.setattr(sessions, 'running', lambda place: {})
    place = Place(Context.from_environ({'HOME': str(tmp_path / 'home')}, target=str(root)), root)
    actions.new(place, 'bridge', 'renderer', 'Expose the lidar', ['reaches'])
    task = store.find(place, 'bridge')
    actions.propose(task, 'adapter', 'the framework side', None, ['src/a/**'])
    actions.propose(task, 'endpoint', 'the device side', None, ['src/b/**'])
    actions.answer_subtask(task, 's1', 'approve', None)
    return place


def args_of(**given):
    defaults = dict(entrypoint='robots-sim', topic='t', name=None, goal=None, paths=None, handoff=None, prompt=None,
                    start=False, print=False, claude_args=[], task=None, subtask=None, lead=False)
    return types.SimpleNamespace(**{**defaults, **given})


def forks(place):
    return registry.load(place.registry_file)['forks']


def sub(place, sid):
    return frontmatter.read((place.root / 'tasks/renderer/bridge/subtasks' / f'{sid}.md').read_text())[0]


def describe_fork_with_a_task():
    def it_takes_the_subtasks_bounds_and_records_both_sides(place):
        started = fork.fork(place, args_of(topic='s1', task='bridge', subtask='s1'), lambda q: False, print)
        [(session_id, record)] = forks(place).items()
        assert record['task'] == 'renderer/bridge' and record['subtask'] == 's1'
        assert record['paths'] == ['src/a/**', 'tasks/renderer/bridge/subtasks/s1.md']
        assert record['goal'] == 'renderer/bridge s1: adapter'
        assert sub(place, 's1')['fork'] == 'robots-sim:s1'
        assert started.environ == {'WS_TASK': 'renderer/bridge', 'WS_SUBTASK': 's1'}

    def it_makes_the_lead_with_the_task_folder_in_its_bounds(place):
        started = fork.fork(place, args_of(topic='lead', task='bridge', lead=True), lambda q: False, print)
        record = next(iter(forks(place).values()))
        assert record['subtask'] == '' and record['paths'] == ['**', 'tasks/renderer/bridge/**']
        task_md = frontmatter.read((place.root / 'tasks/renderer/bridge/task.md').read_text())[0]
        assert task_md['lead'] == 'robots-sim:lead' and started.environ['WS_SUBTASK'] == ''

    def it_refuses_a_subtask_not_active_or_taken(place):
        with pytest.raises(ClaudeError, match='proposed'):
            fork.fork(place, args_of(task='bridge', subtask='s2'), lambda q: False, print)
        fork.fork(place, args_of(topic='a', task='bridge', subtask='s1'), lambda q: False, print)
        with pytest.raises(ClaudeError, match='works on s1'):
            fork.fork(place, args_of(topic='b', task='bridge', subtask='s1'), lambda q: False, print)
        with pytest.raises(ClaudeError, match='no subtask s9'):
            fork.fork(place, args_of(topic='c', task='bridge', subtask='s9'), lambda q: False, print)

    def it_lets_another_fork_take_over_once_the_first_is_done(place):
        fork.fork(place, args_of(topic='a', task='bridge', subtask='s1'), lambda q: False, print)
        with registry.lock(place.registry_file):
            data = registry.load(place.registry_file)
            next(iter(data['forks'].values()))['status'] = 'done'
            registry.save(data, place.registry_file)
        fork.fork(place, args_of(topic='b', task='bridge', subtask='s1'), lambda q: False, print)
        assert sub(place, 's1')['fork'] == 'robots-sim:b'

    def it_needs_a_subtask_or_lead_with_a_task_and_a_task_with_them(place):
        with pytest.raises(ClaudeError, match='--subtask s<N>'):
            fork.fork(place, args_of(task='bridge'), lambda q: False, print)
        with pytest.raises(ClaudeError, match='go with --task'):
            fork.fork(place, args_of(lead=True), lambda q: False, print)

    def it_writes_the_task_into_the_handoff_from_inside_a_session(place):
        inside = Place(Context.from_environ({'HOME': str(place.home), 'CLAUDE_CODE_SESSION_ID': 'x'},
                                            target=str(place.root)), place.root)
        said = fork.fork(inside, args_of(topic='s1', task='bridge', subtask='s1', prompt='go'), lambda q: False, print)
        assert '--task bridge --subtask s1' in said[-1] and not forks(place)
        handoff = place.root / '.ws/agents/handoffs/s1.md'
        fields = frontmatter.read(handoff.read_text())[0]
        assert fields['task'] == 'bridge' and fields['subtask'] == 's1' and fields['lead'] is False
        # started from the handoff alone, the task comes with it
        fork.fork(place, args_of(topic='s1', handoff=str(handoff)), lambda q: False, print)
        assert next(iter(forks(place).values()))['task'] == 'renderer/bridge'

    def it_gives_a_resumed_session_its_task(place, monkeypatch):
        fork.fork(place, args_of(topic='s1', task='bridge', subtask='s1'), lambda q: False, print)
        session_id = next(iter(forks(place)))
        monkeypatch.setattr(sessions, 'find', lambda place, key: types.SimpleNamespace(id=session_id, name='n',
                                                                                        cwd=None))
        assert fork.resume(place, 'n', []).environ == {'WS_TASK': 'renderer/bridge', 'WS_SUBTASK': 's1'}

    def it_shows_the_task_in_the_list_json(place):
        fork.fork(place, args_of(topic='s1', task='bridge', subtask='s1'), lambda q: False, print)
        fork.fork(place, args_of(topic='plain'), lambda q: False, print)
        workspace = json.loads(listing.as_json(place, False))['workspaces'][0]
        by_name = {s['name']: s for s in workspace['entrypoints'][0]['forks']}
        assert (by_name['robots-sim:s1']['task'], by_name['robots-sim:s1']['subtask']) == ('renderer/bridge', 's1')
        assert 'task' not in by_name['robots-sim:plain'] and 'subtask' not in by_name['robots-sim:plain']
