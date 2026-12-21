"""`ws claude fork --task`: the subtask's bounds, the registry entry, the task files, the environment, a handoff
written from inside a session, and `list --json`."""
import json
import types

import pytest

from ws.claude import fork, listing, registry, sessions
from ws.claude.place import ClaudeError, Place
from ws.context import Context
from ws.lib import frontmatter
from ws.task import actions, session, store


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


def finish(place, name, started=True):
    """Marks the fork of that name done; started, it gets a transcript, as a fork that took its first message."""
    with registry.lock(place.registry_file):
        data = registry.load(place.registry_file)
        session_id = next(sid for sid, f in data['forks'].items() if f['name'] == name)
        data['forks'][session_id]['status'] = 'done'
        registry.save(data, place.registry_file)
    if started:
        place.project.mkdir(parents=True, exist_ok=True)
        (place.project / f'{session_id}.jsonl').write_text('{}\n')


def sub(place, sid):
    return frontmatter.read((place.root / 'tasks/renderer/bridge/subtasks' / f'{sid}.md').read_text())[0]


def started(place, name):
    """Gives the fork of a name the transcript Claude Code writes at its first message."""
    [sid] = [sid for sid, f in forks(place).items() if f.get('name') == name]
    transcript = place.project / f'{sid}.jsonl'
    transcript.parent.mkdir(parents=True, exist_ok=True)
    transcript.write_text(json.dumps({'type': 'custom-title', 'customTitle': name}) + '\n')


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
        started(place, 'robots-sim:a')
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

    def it_lets_another_fork_take_over_from_one_never_started(place):
        fork.fork(place, args_of(topic='a', task='bridge', subtask='s1'), lambda q: False, print)
        fork.fork(place, args_of(topic='b', task='bridge', subtask='s1'), lambda q: False, print)
        assert sub(place, 's1')['fork'] == 'robots-sim:b'
        fork.fork(place, args_of(topic='la', task='bridge', lead=True), lambda q: False, print)
        fork.fork(place, args_of(topic='lb', task='bridge', lead=True), lambda q: False, print)
        task_md = frontmatter.read((place.root / 'tasks/renderer/bridge/task.md').read_text())[0]
        assert task_md['lead'] == 'robots-sim:lb'

    def it_forks_again_under_the_name_of_one_never_started(place):
        fork.fork(place, args_of(topic='a', task='bridge', subtask='s1'), lambda q: False, print)
        [old] = forks(place)
        fork.fork(place, args_of(topic='a', task='bridge', subtask='s1'), lambda q: False, print)
        [new] = forks(place)
        assert new != old and sub(place, 's1')['fork'] == 'robots-sim:a'

    def it_refuses_a_handoff_started_after_another_fork_took_its_subtask(place):
        inside = Place(Context.from_environ({'HOME': str(place.home), 'CLAUDE_CODE_SESSION_ID': 'x'},
                                            target=str(place.root)), place.root)
        fork.fork(inside, args_of(topic='a', task='bridge', subtask='s1', prompt='go'), lambda q: False, print)
        assert not sub(place, 's1').get('fork')     # a handoff alone holds nothing
        fork.fork(place, args_of(topic='b', task='bridge', subtask='s1'), lambda q: False, print)
        started(place, 'robots-sim:b')
        with pytest.raises(ClaudeError, match='robots-sim:b works on s1'):
            fork.fork(place, args_of(topic='a', handoff=str(place.root / '.ws/agents/handoffs/a.md')),
                      lambda q: False, print)
        assert sub(place, 's1')['fork'] == 'robots-sim:b'

    def it_lists_a_fork_never_started(place):
        fork.fork(place, args_of(topic='a', task='bridge', subtask='s1'), lambda q: False, print)
        [line] = [line for line in listing.table(place, False) if 'robots-sim:a' in line]
        assert 'fork of robots-sim' in line and 'never started' in line

    def it_lists_a_fork_marked_done_without_a_transcript_as_done(place):
        fork.fork(place, args_of(topic='a', task='bridge', subtask='s1'), lambda q: False, print)
        with registry.lock(place.registry_file):
            data = registry.load(place.registry_file)
            next(iter(data['forks'].values())).update(status='done', done='2026-12-15')
            registry.save(data, place.registry_file)
        [line] = [line for line in listing.table(place, False) if 'robots-sim:a' in line]
        assert 'done 2026-12-15' in line and 'never started' not in line

    def it_needs_a_subtask_or_lead_with_a_task_and_a_task_with_them(place):
        with pytest.raises(ClaudeError, match='--subtask s<N>'):
            fork.fork(place, args_of(task='bridge'), lambda q: False, print)
        with pytest.raises(ClaudeError, match='go with --task'):
            fork.fork(place, args_of(lead=True), lambda q: False, print)

    def it_names_a_fork_without_a_topic_after_its_task_subtask_and_title(place):
        fork.fork(place, args_of(topic=None, task='bridge', subtask='s1'), lambda q: False, print)
        assert sub(place, 's1')['fork'] == 'robots-sim:bridge-s1-adapter'
        assert [f['name'] for f in forks(place).values()] == ['robots-sim:bridge-s1-adapter']

    def it_names_the_lead_without_a_topic_task_name_lead(place):
        fork.fork(place, args_of(topic=None, task='renderer/bridge', lead=True), lambda q: False, print)
        assert next(iter(forks(place).values()))['name'] == 'robots-sim:bridge-lead'

    def it_numbers_the_default_name_once_a_done_fork_holds_it(place):
        fork.fork(place, args_of(topic=None, task='bridge', subtask='s1'), lambda q: False, print)
        finish(place, 'robots-sim:bridge-s1-adapter')
        fork.fork(place, args_of(topic=None, task='bridge', subtask='s1'), lambda q: False, print)
        assert sub(place, 's1')['fork'] == 'robots-sim:bridge-s1-adapter-2'
        finish(place, 'robots-sim:bridge-s1-adapter-2')
        fork.fork(place, args_of(topic=None, task='bridge', subtask='s1'), lambda q: False, print)
        assert sub(place, 's1')['fork'] == 'robots-sim:bridge-s1-adapter-3'

    def it_numbers_the_lead_once_a_done_lead_holds_its_name(place):
        fork.fork(place, args_of(topic=None, task='bridge', lead=True), lambda q: False, print)
        finish(place, 'robots-sim:bridge-lead')
        fork.fork(place, args_of(topic=None, task='bridge', lead=True), lambda q: False, print)
        task_md = frontmatter.read((place.root / 'tasks/renderer/bridge/task.md').read_text())[0]
        assert task_md['lead'] == 'robots-sim:bridge-lead-2'

    def it_reuses_the_name_of_a_fork_never_started_without_a_number(place):
        fork.fork(place, args_of(topic=None, task='bridge', subtask='s1'), lambda q: False, print)
        finish(place, 'robots-sim:bridge-s1-adapter', started=False)
        fork.fork(place, args_of(topic=None, task='bridge', subtask='s1'), lambda q: False, print)
        assert [f['name'] for f in forks(place).values()] == ['robots-sim:bridge-s1-adapter']

    def it_keeps_a_topic_given_by_hand_and_needs_one_without_a_task(place):
        fork.fork(place, args_of(topic='mine', task='bridge', subtask='s1'), lambda q: False, print)
        assert sub(place, 's1')['fork'] == 'robots-sim:mine'
        with pytest.raises(ClaudeError, match='needs a topic'):
            fork.fork(place, args_of(topic=None), lambda q: False, print)

    def it_writes_the_default_name_into_a_handoff_and_its_start_line(place):
        inside = Place(Context.from_environ({'HOME': str(place.home), 'CLAUDE_CODE_SESSION_ID': 'x'},
                                            target=str(place.root)), place.root)
        said = fork.fork(inside, args_of(topic=None, task='bridge', subtask='s1', prompt='go'), lambda q: False,
                         print)
        assert ' bridge-s1-adapter ' in said[-1]
        fields = frontmatter.read((place.root / '.ws/agents/handoffs/bridge-s1-adapter.md').read_text())[0]
        assert fields['for'] == 'robots-sim:bridge-s1-adapter' and fields['topic'] == 'bridge-s1-adapter'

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


def describe_title_words():
    def it_lowers_drops_apostrophes_and_dashes_the_rest():
        assert session.title_words("A subtask's fork: <name>") == 'a-subtasks-fork-name'

    def it_cuts_at_a_word_to_30_characters():
        title = 'Old tasks: a command to make them trackable, and old changes items cleared (0017, 0019)'
        words = session.title_words(title)
        assert words == 'old-tasks-a-command-to-make' and len(words) <= 30
        assert session.title_words('x' * 40) == 'x' * 30
        assert session.title_words('exactly thirty characters long') == 'exactly-thirty-characters-long'
        assert session.title_words('') == ''
