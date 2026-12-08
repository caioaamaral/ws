"""ws.claude.requests, entrypoints and fork, and ws.lib's frontmatter: the strict take, how long closed requests
stay, the setup prompts, and what a fork starts."""
import json
import time
import types
from pathlib import Path

import pytest

from ws.claude import entrypoints, fork, registry, requests, sessions
from ws.claude.place import ClaudeError, Place
from ws.claude.text import iso
from ws.context import Context
from ws.lib import frontmatter


@pytest.fixture
def place(tmp_path, monkeypatch):
    root = tmp_path / 'robots-sim'
    (root / '.ws').mkdir(parents=True)
    (root / '.claude').mkdir()
    (root / '.ws' / 'config').write_text('[workspace]\n\tname = robots-sim\n')
    registry.save({'entrypoints': {'robots-sim': {'id': 'e-1', 'scope': 'workspace'}},
                   'forks': {'f-1': {'name': 'robots-sim:lidar', 'entrypoint': 'robots-sim'}}},
                  root / '.claude' / 'sessions.json')
    monkeypatch.setattr(sessions, 'running', lambda place: {})
    return Place(Context.from_environ({'HOME': str(tmp_path / 'home')}, target=str(root)), root)


def request_file(place, state='pending', closed_days=None):
    fields = {'for': 'robots-sim:lidar', 'from': None, 'asked': '2026-10-01T00:00:00Z', 'state': state}
    if closed_days is not None:
        fields[state] = iso(time.time() - closed_days * 86400)
    path = place.requests_dir / 'robots-sim--lidar' / f'r-{state}-{closed_days}.md'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(frontmatter.write(fields, 'text\n', requests.FIELDS))
    return path


def describe_frontmatter():
    @pytest.mark.parametrize('value', ['third: # not a comment', 'a #tag', '-dash', 'yes', '12', '', ' padded',
                                       'plain words', None, True, ['a/**', 'b'], 'quote "inside"'])
    def it_reads_back_what_it_writes(value):
        fields, body = frontmatter.read(frontmatter.write({'key': value}, 'body\n'))
        assert fields == {'key': value} and body == 'body\n'

    def it_reads_a_block_list():
        assert frontmatter.read('---\npaths:\n  - src/a/**\n  - docs/**\n---\n')[0] == {'paths': ['src/a/**', 'docs/**']}

    def it_reads_no_frontmatter_as_none():
        assert frontmatter.read('# title\n') == ({}, '# title\n')


def describe_take():
    def it_succeeds_only_for_the_call_that_moves_it_from_pending(place):
        path = request_file(place)
        assert requests.take(place, path, 'someone')
        assert not requests.take(place, path, 'another')
        assert frontmatter.read(path.read_text())[0]['taken_by'] == 'someone'

    def it_puts_back_only_its_own(place):
        path = request_file(place)
        requests.take(place, path, 'someone')
        requests.put_back(place, path, 'another')
        assert frontmatter.read(path.read_text())[0]['state'] == 'taken'
        requests.put_back(place, path, 'someone')
        assert frontmatter.read(path.read_text())[0]['state'] == 'pending'


def describe_prune():
    def it_deletes_what_was_closed_before_claude_codes_cleanup_period(place):
        old, recent, pending = request_file(place, 'done', 40), request_file(place, 'declined', 10), request_file(place)
        assert requests.prune(place, dry=True) == 1 and old.exists()
        assert requests.prune(place) == 1
        assert not old.exists() and recent.exists() and pending.exists()

    def it_follows_cleanup_period_days_and_a_shorter_kept_days(place):
        (place.root / '.claude' / 'settings.json').write_text(json.dumps({'cleanupPeriodDays': 7}))
        assert requests.closed_kept_days(place) == 7
        (place.root / '.ws' / 'config').write_text('[workspace]\n\tname = robots-sim\n'
                                                   '[claude]\n\trequests-kept-days = 3\n')
        assert requests.closed_kept_days(Place(place.context, place.root)) == 3
        (place.root / '.ws' / 'config').write_text('[workspace]\n\tname = robots-sim\n'
                                                   '[claude]\n\trequests-kept-days = 60\n')
        assert requests.closed_kept_days(Place(place.context, place.root)) == 7


def describe_setup_prompts():
    def it_names_the_workspace_from_its_config_and_keeps_the_fork_wording(place):
        for prompt in (entrypoints.setup_prompt(place, 'robots-sim', 'workspace'),
                       entrypoints.setup_prompt(place, 'robots-sim/foo-bar', 'foo_bar')):
            assert 'the workspace `robots-sim`' in prompt and entrypoints.FORKED_LATER in prompt


def fork_args(**given):
    defaults = dict(entrypoint='robots-sim', topic='t', name=None, goal=None, paths=None, handoff=None, prompt=None,
                    start=False, print=False, claude_args=[])
    return types.SimpleNamespace(**{**defaults, **given})


def describe_fork():
    def it_starts_claude_with_the_inbox_first_and_the_prompt_last(place):
        started = fork.fork(place, fork_args(prompt='go\nnow'), lambda q: False, print)
        assert started.argv[:2] == ['claude', '--mcp-config']
        assert started.argv[3:5] == ['--dangerously-load-development-channels', 'server:ws-inbox']
        assert started.argv[-1] == 'go\nnow' and started.environ == {'MCP_PROTOCOL_NEGOTIATION': 'legacy'}
        server = json.loads(started.argv[2])['mcpServers']['ws-inbox']
        assert server['args'][:2] == ['-C', str(place.root)] and server['command'].endswith('/bin/ws')
        record = next(f for f in registry.load(place.registry_file)['forks'].values() if f['name'] == 'robots-sim:t')
        assert record['goal'] == 'go' and record['prompt'] == 'go\nnow'

    def it_leaves_the_inbox_out_when_the_channel_is_off(place):
        (place.root / '.ws' / 'config').write_text('[workspace]\n\tname = robots-sim\n[claude]\n\tchannel = false\n')
        started = fork.fork(Place(place.context, place.root), fork_args(), lambda q: False, print)
        assert '--mcp-config' not in started.argv and started.environ == {}

    def it_refuses_a_sentence_given_as_claude_arguments(place):
        with pytest.raises(ClaudeError, match='--prompt'):
            fork.fork(place, fork_args(claude_args=['do', 'it']), lambda q: False, print)
        fork.check_claude_args(['--model', 'opus'])


def describe_ask():
    def _running_without_inbox(place, monkeypatch):
        from ws.claude import inbox
        monkeypatch.setattr(sessions, 'running', lambda place: {'f-1': {'pid': 1, 'sessionId': 'f-1'}})
        monkeypatch.setattr(inbox, 'has_channel', lambda place, info: False)

    def it_refuses_a_session_running_without_the_inbox(place, monkeypatch):
        _running_without_inbox(place, monkeypatch)
        with pytest.raises(ClaudeError, match='--queue'):
            requests.ask(place, 'robots-sim:lidar', 'do it', False)
        assert not place.requests_dir.exists()

    def it_leaves_the_file_for_its_next_start_with_queue(place, monkeypatch):
        _running_without_inbox(place, monkeypatch)
        said = requests.ask(place, 'robots-sim:lidar', 'do it', False, queue=True)
        assert 'next start' in said
        [request] = requests.open_ones(place)
        assert request['for'] == 'robots-sim:lidar' and request['state'] == 'pending' and request['text'] == 'do it'
