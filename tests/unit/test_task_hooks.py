"""The hooks of a fork with a task: WS_TASK and WS_SUBTASK in $CLAUDE_ENV_FILE, task.md, the subtask and the open
items that concern it in the start context, its task's peers first; a fork without a task sees none of it."""
import json

import pytest

from ws.claude import hooks, inbox, peers, registry, requests, sessions
from ws.claude.place import Place
from ws.context import Context
from ws.task import actions, store


@pytest.fixture
def world(tmp_path, monkeypatch):
    root = tmp_path / 'robots-sim'
    (root / '.ws').mkdir(parents=True)
    (root / '.claude').mkdir()
    (root / '.ws' / 'config').write_text('[workspace]\n\tname = robots-sim\n')
    reg = {'entrypoints': {'robots-sim': {'id': 'e-1', 'scope': 'workspace'}},
           'forks': {'f-lead': {'name': 'rs:lead', 'entrypoint': 'robots-sim', 'goal': 'lead', 'paths': ['tasks/**'],
                                'task': 'renderer/bridge', 'subtask': ''},
                     'f-1': {'name': 'rs:s1', 'entrypoint': 'robots-sim', 'goal': 'adapter', 'paths': ['src/a/**'],
                             'task': 'renderer/bridge', 'subtask': 's1'},
                     'f-2': {'name': 'rs:s2', 'entrypoint': 'robots-sim', 'goal': 'endpoint', 'paths': ['src/b/**'],
                             'task': 'renderer/bridge', 'subtask': 's2'},
                     'f-near': {'name': 'rs:near', 'entrypoint': 'robots-sim', 'goal': 'near', 'paths': ['src/a/x/**']},
                     'f-plain': {'name': 'rs:plain', 'entrypoint': 'robots-sim', 'goal': 'plain',
                                 'paths': ['src/b/**']}}}
    registry.save(reg, root / '.claude' / 'sessions.json')
    live = {sid: {'status': 'busy', 'sessionId': sid} for sid in ('f-lead', 'f-1', 'f-2', 'f-near', 'f-plain')}
    monkeypatch.setattr(sessions, 'running', lambda place: live)
    monkeypatch.setattr(Place, 'workspaces', lambda self: [])
    env_file = tmp_path / 'env'

    def place_for(**environ):
        return Place(Context.from_environ({'HOME': str(tmp_path / 'home'), 'XDG_STATE_HOME': str(tmp_path / 'st'),
                                           'CLAUDE_ENV_FILE': str(env_file), **environ}, target=str(root)), root)
    place = place_for()
    actions.new(place, 'bridge', 'renderer', 'Expose the lidar', ['reaches'])
    task = store.find(place, 'bridge')
    for title, paths in (('adapter', ['src/a/**']), ('endpoint', ['src/b/**'])):
        actions.propose(task, title, 'needed', None, paths)
    actions.add_item(task, 'gate', 'split', 'G1', [], ['s1', 's2'], [], None, None, None)
    actions.answer(task, 'i3', 'approve', None, [])
    actions.add_item(task, 'contract', 'a field for s1', None, ['s1'], [], [], None, None, None)   # i4
    actions.add_item(task, 'contract', 'a field for s2', None, ['s2'], [], [], None, None, None)   # i5

    class World:
        pass
    w = World()
    w.root, w.place, w.place_for, w.env_file, w.task = root, place, place_for, env_file, task
    return w


def task_block(text):
    """The start context's rules of task work, without the brief notice or task.md that come with them."""
    begin = text.index('You work on the task')
    return text[begin:text.index('\n\n', begin)]


def start(world, session_id, event='SessionStart'):
    said = hooks.on_peers(world.place, json.dumps({'session_id': session_id, 'hook_event_name': event}))
    return json.loads(said)['hookSpecificOutput']['additionalContext'] if said else None


def describe_session_start():
    def it_writes_the_task_into_the_env_file_once(world):
        start(world, 'f-1')
        start(world, 'f-1')
        text = world.env_file.read_text()
        assert text.count("export WS_TASK=renderer/bridge\n") == 1 and text.count('export WS_SUBTASK=s1\n') == 1

    def it_gives_the_lead_an_empty_subtask(world):
        start(world, 'f-lead')
        assert "export WS_SUBTASK=''" in world.env_file.read_text()

    def it_adds_the_task_the_subtask_and_the_items_that_concern_it(world):
        text = start(world, 'f-1')
        assert 'You work on the task `renderer/bridge` as the subtask s1' in text
        assert 'goal: Expose the lidar' in text and 'title: adapter' in text and '## Handoff notes' in text
        assert 'i4' in text and 'a field for s2' not in text

    def it_tells_a_worker_to_ask_the_lead_and_never_the_user(world):
        actions.set_lead(world.task, 'rs:lead', lambda name: False)
        text = task_block(start(world, 'f-1'))
        assert 'You never ask the user: send the question to the lead (SendMessage to `rs:lead`)' in text
        assert 'AskUserQuestion' in text and '--side' not in text and 'ws task inbox add' not in text

    def it_tells_the_lead_to_ask_only_through_the_inbox(world):
        text = task_block(start(world, 'f-lead'))
        assert ('You ask the user only through the inbox: `ws task inbox add renderer/bridge --type '
                '<gate|contract|decision-batch|criterion|approval>') in text
        assert '`decision-batch`' in text and 'A worker never asks the user' in text and '--side' not in text

    def it_says_to_record_the_pr_done_waits_for(world):
        assert 'ws task subtask pr renderer/bridge s1 <package>#<n>' in start(world, 'f-1')
        assert 'ws task subtask pr ' not in start(world, 'f-lead')

    def it_lists_the_tasks_peers_first_whatever_their_bounds(world):
        text = start(world, 'f-1')
        task_block = text.index('Sessions running now on the same task')
        assert text.index('`rs:lead`') > task_block and text.index('`rs:s2`') > task_block
        assert 's2 (active): endpoint' in text
        # a peer by overlap comes after, and a task peer is not listed twice
        assert text.index('`rs:near`') > text.index('`rs:s2`') and text.count('`rs:s2`') == 1

    def it_changes_nothing_for_a_fork_without_a_task(world):
        world.env_file.unlink(missing_ok=True)
        text = start(world, 'f-plain')
        assert 'same task' not in text and 'You work on the task' not in text
        assert not world.env_file.exists() or 'WS_TASK' not in world.env_file.read_text()
        assert [p['name'] for p in peers.describe(world.place, 'f-plain', registry.load(world.place.registry_file))[1]] \
            == ['rs:s2']


def describe_the_requests_a_session_is_given():
    """The start hook's notice and the ws inbox's: a task fork never proposes in the chat (ADR 0003, D5)."""
    @pytest.fixture
    def told(world, monkeypatch):
        monkeypatch.setattr(requests.sessions, 'process_started_at', lambda pid: None)
        actions.set_lead(world.task, 'rs:lead', lambda name: False)

        def both(session_id):
            name = registry.load(world.place.registry_file)['forks'][session_id]['name']
            requests.ask(world.place, name, 'Do it', False, queue=True)
            return requests.for_start(world.place, session_id), inbox.notice(world.place, session_id)
        return both

    def it_sends_a_worker_to_its_lead(told):
        for text in told('f-1'):
            assert 'ws claude request rs:lead "<question>"' in text and 'SendMessage to `rs:lead`' in text
            assert 'once the user agrees' not in text and 'tell the user' not in text
            assert 'ws task inbox add' not in text and '--decline <id>' in text

    def it_sends_the_lead_to_the_inbox(told):
        for text in told('f-lead'):
            assert 'ws task inbox add renderer/bridge --type' in text
            assert 'once the user agrees' not in text and 'tell the user' not in text

    def it_keeps_the_proposal_in_the_chat_outside_a_task(told):
        at_start, running = told('f-plain')
        assert at_start.startswith(requests.NOTICE + '\n') and running == inbox.NOTICE
        assert requests.PROPOSE in at_start and requests.PROPOSE in running

    def it_decides_a_request_of_a_done_fork_without_the_user(world, told):
        reg = registry.load(world.place.registry_file)
        for session_id in ('f-1', 'f-lead', 'f-plain'):
            reg['forks'][session_id]['status'] = 'done'
        registry.save(reg, world.place.registry_file)
        assert 'Decide with your lead (`rs:lead`) whether' in told('f-1')[0]
        assert 'Decide yourself whether' in told('f-lead')[0]
        assert requests.DONE_NOTICE in told('f-plain')[0]

    @pytest.mark.parametrize('session_id', ['f-1', 'f-lead', 'f-plain'])
    def it_names_the_channel_whether_or_not_a_plugin_starts_it(world, session_id):
        text = inbox.notice(world.place, session_id)
        assert '<channel> events whose source names ws-inbox' in text and 'source="' not in text

    def it_starts_the_inbox_when_the_registry_does_not_read(world):
        world.place.registry_file.write_text('{"forks": ')
        assert inbox.notice(world.place, 'f-1') == inbox.NOTICE


def describe_brief_questions():
    def _ask(world, session, *extra):
        import types
        from ws.claude import briefs
        args = types.SimpleNamespace(action='ask', session=session, text='Which rate?', option=None, recommend=None,
                                     link=None, side='--side' in extra)
        return briefs.command(world.place, registry.load(world.place.registry_file), args)

    @pytest.mark.parametrize('extra', [(), ('--side',)])
    def it_refuses_every_question_of_a_worker_naming_the_lead(world, extra):
        from ws.claude.place import ClaudeError
        with pytest.raises(ClaudeError, match=r'A worker never asks the user: send the question to the lead'):
            _ask(world, 'rs:s1', *extra)

    @pytest.mark.parametrize('extra', [(), ('--side',)])
    def it_refuses_every_question_of_the_lead_naming_the_inbox(world, extra):
        from ws.claude.place import ClaudeError
        with pytest.raises(ClaudeError, match=r'ws task inbox add renderer/bridge --type <gate\|contract\|'):
            _ask(world, 'rs:lead', *extra)

    def it_takes_any_question_from_a_fork_without_a_task(world):
        assert _ask(world, 'rs:plain') == 'q1'
        assert _ask(world, 'rs:plain', '--side') == 'q2'
