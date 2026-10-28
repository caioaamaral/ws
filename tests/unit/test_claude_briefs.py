"""ws.claude.briefs and names: the brief's instructions, the format check, and a /rename taken by the hook, which moves
the brief and the requests and is refused, once, for a bad or taken name."""
import json
from pathlib import Path

import pytest

from ws.claude import briefs, hooks, registry, sessions
from ws.claude.place import Place
from ws.context import Context


@pytest.fixture
def world(tmp_path, monkeypatch):
    root = tmp_path / 'ws'
    (root / '.ws').mkdir(parents=True)
    (root / '.claude').mkdir()
    (root / '.ws' / 'config').write_text('[workspace]\n\tname = ws\n')
    context = Context.from_environ({'HOME': str(tmp_path / 'home'), 'XDG_STATE_HOME': str(tmp_path / 'state')},
                                   target=str(root))
    place = Place.of(context)
    registry.save({'entrypoints': {'ws': {'id': 'e-ws', 'scope': 'workspace'}},
                   'forks': {'f-a': {'name': 'ws:a', 'entrypoint': 'ws', 'goal': 'the goal of a'},
                             'f-b': {'name': 'ws:b', 'entrypoint': 'ws', 'goal': 'the goal of b'}}},
                  place.registry_file)
    names = {'f-a': 'ws:a', 'f-b': 'ws:b'}
    monkeypatch.setattr(sessions, 'running', lambda place: {
        sid: {'cwd': str(root), 'status': 'idle', 'name': name, 'nameSource': 'user'} for sid, name in names.items()})
    monkeypatch.setattr(Place, 'workspaces', lambda self: [])
    return place, names


def said(place, session, event):
    out = hooks.on_peers(place, json.dumps({'session_id': session, 'hook_event_name': event}))
    return json.loads(out)['hookSpecificOutput']['additionalContext'] if out else ''


def describe_the_instructions():
    @pytest.mark.parametrize('needle', ['AskUserQuestion', 'a side answer is never written into done',
                                        'Every question your reply asks', "after your reply's last question",
                                        'never edit its file'])
    def it_says_what_the_trials_taught(needle):
        assert needle in briefs.NOTICE

    def it_stays_short():
        assert len(briefs.NOTICE) < 1800


def describe_check():
    def it_reads_both_versions():
        assert briefs.check({'version': 2, 'session': 's', 'done': '', 'next': '', 'updated': '', 'questions': []}) is None
        assert briefs.check({'version': 1, 'session': 's', 'brief': {'done': 'd', 'next': 'n'}, 'answered': False,
                             'questions': []}) is None

    def it_refuses_a_recommendation_that_is_not_an_option():
        brief = {'version': 2, 'session': 's', 'done': '', 'next': '', 'updated': '',
                 'questions': [{'id': 'q1', 'text': 'T?', 'options': [{'label': 'x'}], 'recommended': -1}]}
        assert briefs.check(brief) == 'q1: recommended is not one of its options'

    def it_wants_an_answer_with_its_time():
        brief = {'version': 2, 'session': 's', 'done': '', 'next': '', 'updated': '',
                 'questions': [{'id': 'q1', 'text': 'T?', 'answer': 'a'}]}
        assert briefs.check(brief) == 'q1: an answer comes with its time'


def describe_a_rename_taken_by_the_hook():
    def it_moves_the_brief_and_the_requests_and_records_the_event(world):
        place, names = world
        (place.briefs_dir).mkdir(parents=True)
        (place.briefs_dir / 'ws--a.json').write_text(json.dumps({'version': 2, 'session': 'ws:a', 'done': '',
                                                                 'next': '', 'updated': '', 'questions': []}))
        (place.requests_dir / 'ws--a').mkdir(parents=True)
        (place.requests_dir / 'ws--a' / 'r1.md').write_text('---\nfor: ws:a\nstate: pending\n---\nx\n')
        names['f-a'] = 'ws:after-rename'
        said(place, 'f-a', 'UserPromptSubmit')
        assert registry.load(place.registry_file)['forks']['f-a']['name'] == 'ws:after-rename'
        assert (place.briefs_dir / 'ws--after-rename.json').exists() and not (place.briefs_dir / 'ws--a.json').exists()
        assert json.loads((place.briefs_dir / 'ws--after-rename.json').read_text())['session'] == 'ws:after-rename'
        assert 'for: ws:after-rename' in (place.requests_dir / 'ws--after-rename' / 'r1.md').read_text()
        assert not (place.requests_dir / 'ws--a').exists()
        events = [json.loads(line) for day in (place.root / 'metrics/raw/ws').glob('*.jsonl')
                  for line in day.read_text().splitlines()]
        assert any(e['event'] == 'rename' and e['name'] == 'ws:after-rename' and e['old_name'] == 'ws:a'
                   for e in events)

    def it_refuses_a_taken_name_and_says_so_once(world):
        place, names = world
        names['f-a'] = 'ws:b'
        assert 'was not taken by ws: another session has that name' in said(place, 'f-a', 'UserPromptSubmit')
        assert registry.load(place.registry_file)['forks']['f-a']['name'] == 'ws:a'
        assert 'was not taken' not in said(place, 'f-a', 'UserPromptSubmit')

    def it_refuses_a_name_that_does_not_read_entrypoint_topic(world):
        place, names = world
        names['f-a'] = 'Not A Name'
        assert 'does not read <entrypoint>:<topic>' in said(place, 'f-a', 'UserPromptSubmit')
