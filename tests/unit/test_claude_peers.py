"""ws.claude.bounds, peers and hooks: overlap, inherited and declared bounds, the reminder, peers across workspaces
(nested, beside, through links), the hooks' change detection, /rename taken by the hook, done sessions, the running
sessions' files and the legacy sessions."""
import io
import json
import os
from pathlib import Path

import pytest

from ws.claude import bounds, hooks, peers, registry, sessions
from ws.claude.place import Place, read_conf
from ws.context import Context


def workspace(root: Path, name: str) -> Path:
    (root / '.ws').mkdir(parents=True, exist_ok=True)
    (root / '.ws' / 'config').write_text(f'[workspace]\n\tname = {name}\n')
    return root


def fixture_registry():
    return {
        'entrypoints': {'ws': {'id': 'e-ws', 'scope': 'workspace'}, 'ws/pkg': {'id': 'e-pkg', 'scope': 'pkg'}},
        'forks': {
            'f-bare': {'name': 'ws:bare', 'entrypoint': 'ws'},
            'f-goal': {'name': 'pkg:goal', 'entrypoint': 'ws/pkg', 'goal': 'a goal'},
            'f-full': {'name': 'ws:full', 'entrypoint': 'ws', 'goal': 'docs work', 'paths': ['docs/**']},
            'f-other': {'name': 'ws:other', 'entrypoint': 'ws', 'goal': 'elsewhere', 'paths': ['src/other/**']},
        }}


@pytest.fixture
def world(tmp_path, monkeypatch):
    """A workspace `ws` with a package rule and the registry above; the running sessions and the workspaces the
    search finds are set by each spec (`running`, `found`)."""
    root = workspace(tmp_path / 'ws', 'ws')
    (root / '.claude' / 'rules').mkdir(parents=True)
    (root / '.claude' / 'rules' / 'pkg.md').write_text('---\npaths:\n  - "src/pkg/**"\n  - "plans/pkg/**"\n---\n')
    context = Context.from_environ({'HOME': str(tmp_path / 'home'), 'XDG_STATE_HOME': str(tmp_path / 'state')},
                                   target=str(root))
    place = Place.of(context)
    reg = fixture_registry()
    registry.save(reg, place.registry_file)
    state = {'running': {}, 'found': []}
    monkeypatch.setattr(sessions, 'running', lambda place: state['running'])
    monkeypatch.setattr(Place, 'workspaces', lambda self: state['found'])

    class World:
        pass
    w = World()
    w.root, w.place, w.registry, w.state, w.tmp = root, place, reg, state, tmp_path
    return w


def names_of(found):
    return [p['name'] for p in found]


def describe_overlap():
    def it_compares_fixed_prefixes_by_component():
        assert bounds.overlap(['**'], ['src/a/**'])
        assert bounds.overlap(['src/a/**'], ['src/a/x.md'])
        assert not bounds.overlap(['src/a/**'], ['src/b/**'])
        assert not bounds.overlap(['src/ab/**'], ['src/a/**'])
        assert bounds.overlap(['plans/x/**', 'docs/y/**'], ['docs/**'])

    def it_leaves_a_nested_workspace_out_of_the_outer_bounds(tmp_path):
        root, inner = tmp_path, tmp_path / 'inner'
        assert not bounds.overlap([f'{root}/**'], [f'{inner}/**'], [inner])
        assert bounds.overlap([f'{root}/**'], [f'{root}/CLAUDE.md'], [inner])
        assert bounds.overlap([f'{inner}/x/**'], [f'{inner}/x/a.md'], [inner])

    def it_resolves_the_fixed_prefix_through_links(tmp_path):
        root, inner = tmp_path / 'root', tmp_path / 'root' / 'inner'
        (inner / 'real' / 'doc').mkdir(parents=True)
        (root / 'docs-link').symlink_to(inner / 'real' / 'doc')
        assert bounds.resolve('src/**') == 'src/**'
        assert bounds.resolve(f'{root}/not-yet/**') == f'{root}/not-yet/**'
        assert bounds.resolve(f'{root}/docs-link/**') == f'{inner}/real/doc/**'
        assert bounds.resolve(f'{root}/docs-link/new/*.md') == f'{inner}/real/doc/new/*.md'
        assert bounds.overlap([f'{root}/docs-link/**'], [f'{inner}/real/doc/a.md'])
        assert not bounds.overlap([f'{root}/docs-link/**'], [f'{inner}/real/other/**'])
        assert bounds.overlap([f'{root}/**'], [f'{root}/docs-link/**'], [inner], [inner])
        (tmp_path / 'root-link').symlink_to(root)
        assert bounds.overlap([f'{tmp_path}/root-link/docs/**'], [f'{root}/docs/a.md'])


def describe_bounds():
    def it_gives_a_workspace_fork_the_whole_workspace(world):
        assert bounds.of(world.place, 'f-bare', world.registry)[2] == ['**']

    def it_gives_a_package_fork_its_rules_paths(world):
        assert bounds.of(world.place, 'f-goal', world.registry)[2] == ['src/pkg/**', 'plans/pkg/**']

    def it_keeps_declared_paths(world):
        assert bounds.of(world.place, 'f-full', world.registry)[2] == ['docs/**']

    def it_spans_the_workspace_for_an_unregistered_session(world):
        assert bounds.of(world.place, 'unknown', world.registry)[2:] == (['**'], False)

    def it_reminds_of_what_is_not_declared(world):
        assert 'goal and bounds are not declared' in bounds.nag(world.place, 'f-bare', world.registry)
        assert 'bounds is not declared' in bounds.nag(world.place, 'f-goal', world.registry)
        assert bounds.nag(world.place, 'f-full', world.registry) is None


def describe_peers():
    def it_finds_the_running_sessions_whose_bounds_overlap(world):
        root = str(world.root)
        world.state['running'].update({
            'f-bare': {'cwd': root, 'status': 'busy'}, 'f-goal': {'cwd': root, 'status': 'idle'},
            'f-full': {'cwd': root, 'status': 'busy'}, 'f-other': {'cwd': root, 'status': 'idle'},
            'e-ws': {'cwd': root}, 'stranger': {'cwd': '/elsewhere'}})
        world.state['found'] = [world.root.resolve()]
        assert names_of(peers.of(world.place, 'f-full', world.registry)) == ['ws:bare']
        assert names_of(peers.of(world.place, 'f-bare', world.registry)) == ['pkg:goal', 'ws:full', 'ws:other']
        text, _ = peers.describe(world.place, 'f-bare', world.registry)
        assert 'goal: docs work' in text and 'bounds: docs/**' in text

    def it_leaves_out_a_nested_workspaces_sessions_but_those_bound_to_the_outer(world):
        root, inner = world.root, workspace(world.root / 'inner', 'inner')
        world.state['found'] = [root.resolve(), inner.resolve()]
        world.state['running'].update({'f-bare': {'cwd': str(root), 'status': 'busy'},
                                       'n-bare': {'cwd': str(inner), 'status': 'busy'}})
        assert 'n-bare' not in names_of(peers.of(world.place, 'f-bare', world.registry))
        (inner / '.claude').mkdir()
        (inner / '.claude' / 'sessions.json').write_text(json.dumps({'entrypoints': {}, 'forks': {
            'n-bare': {'name': 'inner:bare'},
            'n-out': {'name': 'inner:out', 'goal': 'outer file', 'paths': [f'{root}/CLAUDE.md']}}}))
        world.state['running']['n-out'] = {'cwd': str(inner), 'status': 'busy'}
        found = peers.of(world.place, 'f-bare', world.registry)
        assert names_of(found) == ['inner:out']
        assert found[0]['workspace'] == 'inner'

    def it_finds_a_peer_in_a_workspace_beside_this_one(world):
        beside = workspace(world.tmp / 'beside', 'beside')
        (beside / '.claude').mkdir()
        (beside / '.claude' / 'sessions.json').write_text(json.dumps({'entrypoints': {}, 'forks': {
            'b-doc': {'name': 'beside:doc', 'goal': 'our docs', 'paths': [f'{world.root}/docs/a.md']}}}))
        world.state['found'] = [world.root.resolve(), beside.resolve()]
        world.state['running']['b-doc'] = {'cwd': str(beside), 'status': 'idle'}
        found = peers.of(world.place, 'f-full', world.registry)
        assert [(p['name'], p['workspace']) for p in found] == [('beside:doc', 'beside')]

    def it_meets_a_bound_through_a_link_with_one_on_the_real_path(world):
        root, inner = world.root, workspace(world.root / 'inner', 'inner')
        (inner / 'real' / 'doc').mkdir(parents=True)
        (root / 'docs-link').symlink_to(inner / 'real' / 'doc')
        world.registry['forks']['f-link'] = {'name': 'ws:link', 'entrypoint': 'ws', 'goal': 'through the link',
                                             'paths': ['docs-link/**']}
        (inner / '.claude').mkdir()
        (inner / '.claude' / 'sessions.json').write_text(json.dumps({'entrypoints': {}, 'forks': {
            'n-doc': {'name': 'inner:doc', 'goal': 'the real folder', 'paths': ['real/doc/**']}}}))
        world.state['found'] = [root.resolve(), inner.resolve()]
        world.state['running'].update({'f-bare': {'cwd': str(root), 'status': 'busy'},
                                       'f-link': {'cwd': str(root), 'status': 'busy'},
                                       'n-doc': {'cwd': str(inner), 'status': 'busy'}})
        assert names_of(peers.of(world.place, 'f-link', world.registry)) == ['inner:doc', 'ws:bare']
        assert 'inner:doc' not in names_of(peers.of(world.place, 'f-bare', world.registry))
        text, _ = peers.describe(world.place, 'f-link', world.registry)
        assert '`inner:doc` (busy, in the workspace inner)' in text

    def it_leaves_out_a_done_fork(world):
        world.state['running'].update({'f-bare': {'cwd': str(world.root)}, 'f-other': {'cwd': str(world.root)}})
        world.registry['forks']['f-other'].update(status='done', done='2026-10-07')
        assert 'ws:other' not in names_of(peers.of(world.place, 'f-bare', world.registry))



def describe_shared():
    """One Shared for the peers of many sessions (ws claude list) gives each the peers it gets alone."""
    @pytest.fixture
    def crowd(world):
        root, inner = world.root, workspace(world.root / 'inner', 'inner')
        beside = workspace(world.tmp / 'beside', 'beside')
        (inner / 'real' / 'doc').mkdir(parents=True)
        (root / 'docs-link').symlink_to(inner / 'real' / 'doc')
        world.registry['forks']['f-link'] = {'name': 'ws:link', 'entrypoint': 'ws', 'goal': 'through the link',
                                             'paths': ['docs-link/**']}
        world.registry['forks']['f-other'].update(status='done', done='2026-10-07')
        registry.save(world.registry, world.place.registry_file)
        for folder, forks in ((inner, {'n-doc': {'name': 'inner:doc', 'goal': 'the real folder',
                                                 'paths': ['real/doc/**']},
                                       'n-out': {'name': 'inner:out', 'goal': 'outer file',
                                                 'paths': [f'{root}/CLAUDE.md']}}),
                              (beside, {'b-doc': {'name': 'beside:doc', 'goal': 'our docs',
                                                  'paths': [f'{root}/docs/a.md']}, 'b-any': {}})):
            (folder / '.claude').mkdir()
            (folder / '.claude' / 'sessions.json').write_text(json.dumps({'entrypoints': {}, 'forks': forks}))
        world.state['found'] = [root.resolve(), inner.resolve(), beside.resolve()]
        world.state['running'].update({sid: {'cwd': str(root), 'status': 'busy'} for sid in
                                       ('f-bare', 'f-goal', 'f-full', 'f-other', 'f-link', 'e-ws', 'unknown')})
        world.state['running'].update({'n-doc': {'cwd': str(inner), 'status': 'idle'},
                                       'n-out': {'cwd': str(inner / 'real'), 'status': 'busy'},
                                       'b-doc': {'cwd': str(beside), 'status': 'idle', 'name': 'renamed',
                                                 'nameSource': 'user'},
                                       'b-any': {'cwd': str(beside)}, 'stranger': {'cwd': '/elsewhere'}})
        world.inner, world.beside = inner, beside
        return world

    def _places(crowd):
        return [(crowd.place.at(root), registry.load(crowd.place.at(root).registry_file))
                for root in (crowd.root, crowd.inner, crowd.beside)]

    def it_gives_every_session_the_peers_it_gets_alone(crowd):
        shared = peers.Shared(crowd.place)
        alone, together = {}, {}
        for place, reg in _places(crowd):
            for sid in crowd.state['running']:
                alone[place.root, sid] = peers.of(place, sid, reg)
                together[place.root, sid] = peers.of(place, sid, reg, shared)
        assert together == alone
        assert any(len(found) > 1 for found in alone.values())
        assert any(p['workspace'] == 'beside' and p['name'] == 'renamed' for found in alone.values() for p in found)

    def it_describes_a_session_the_same_way(crowd):
        shared = peers.Shared(crowd.place)
        for sid in ('f-bare', 'f-link', 'f-full'):
            assert peers.describe(crowd.place, sid, crowd.registry, shared) == peers.describe(crowd.place, sid,
                                                                                                crowd.registry)

    def it_follows_the_registry_a_call_passes(crowd):
        shared = peers.Shared(crowd.place)
        assert 'ws:full' in names_of(peers.of(crowd.place, 'f-bare', crowd.registry, shared))
        changed = json.loads(json.dumps(crowd.registry))
        changed['forks']['f-full']['paths'] = ['src/far/**']
        changed['forks']['f-bare']['paths'] = ['docs/**']
        assert 'ws:full' not in names_of(peers.of(crowd.place, 'f-bare', changed, shared))

    def it_reads_the_running_sessions_and_the_workspaces_once(crowd, monkeypatch):
        from ws.claude import listing
        reads = {'running': 0, 'found': 0}

        def running(place):
            reads['running'] += 1
            return crowd.state['running']

        def found(self):
            reads['found'] += 1
            return crowd.state['found']
        monkeypatch.setattr(sessions, 'running', running)
        monkeypatch.setattr(Place, 'workspaces', found)
        listed = json.loads(listing.as_json(crowd.place, True))
        assert reads == {'running': 1, 'found': 1}
        forks = [f for w in listed['workspaces'] for e in w.get('entrypoints', []) for f in e['forks']]
        bare = next(f for f in forks if f['id'] == 'f-bare')
        assert [p['name'] for p in bare['peers']] == names_of(peers.of(crowd.place, 'f-bare', crowd.registry))


def hook(world, session, event, **environ):
    place = Place(Context.from_environ({**world.place.context.environ, **environ}, target=str(world.root)),
                  world.root)
    said = hooks.on_peers(place, json.dumps({'session_id': session, 'hook_event_name': event}))
    return json.loads(said)['hookSpecificOutput']['additionalContext'] if said else ''


def describe_the_peers_hook():
    @pytest.fixture
    def live(world):
        root = str(world.root)
        world.state['running'].update({sid: {'cwd': root, 'status': 'busy'} for sid in
                                       ('f-bare', 'f-goal', 'f-full', 'f-other')})
        return world

    def it_speaks_at_start_and_stays_quiet_while_the_peers_stay(live):
        assert hook(live, 'f-full', 'SessionStart')
        assert hook(live, 'f-full', 'UserPromptSubmit') == ''

    def it_repeats_the_reminder_while_undeclared(live):
        assert 'not declared' in hook(live, 'f-bare', 'SessionStart')
        assert 'not declared' in hook(live, 'f-bare', 'UserPromptSubmit')

    def it_speaks_when_a_new_peer_appears(live):
        hook(live, 'f-full', 'SessionStart')
        live.state['running']['f-new'] = {'cwd': str(live.root), 'status': 'busy'}
        assert 'changed' in hook(live, 'f-full', 'UserPromptSubmit')

    def it_tells_an_entrypoint_nothing(live):
        assert hook(live, 'e-ws', 'SessionStart') == ''

    def it_says_nothing_during_a_setup(live):
        assert hook(live, 'f-full', 'SessionStart', WS_SETUP='1') == ''

    def it_tells_a_done_session_only_that_its_goal_is_done(live):
        live.registry['forks']['f-other'].update(status='done', done='2026-10-07')
        registry.save(live.registry, live.place.registry_file)
        assert hook(live, 'f-other', 'UserPromptSubmit') == bounds.DONE_NOTICE

    def it_takes_a_rename_the_user_gave_and_ignores_another(live):
        live.state['running']['f-other'] = {'cwd': str(live.root), 'name': 'ws:renamed', 'nameSource': 'user'}
        live.state['running']['f-goal'] = {'cwd': str(live.root), 'name': 'auto title', 'nameSource': 'auto'}
        text = hook(live, 'f-bare', 'SessionStart')
        forks = registry.load(live.place.registry_file)['forks']
        assert forks['f-other']['name'] == 'ws:renamed' and forks['f-goal']['name'] == 'pkg:goal'
        assert '`ws:renamed`' in text and '`ws:other`' not in text

    def it_gives_the_start_hook_the_brief_and_fork_instructions_once(live):
        from ws.claude.briefs import NOTICE
        assert NOTICE in hook(live, 'f-full', 'SessionStart') and hooks.FORK_NOTICE in hook(live, 'f-full', 'SessionStart')
        assert NOTICE not in hook(live, 'f-full', 'UserPromptSubmit')


def describe_running():
    def it_counts_a_pid_only_when_its_start_time_matches(tmp_path, monkeypatch):
        home = tmp_path / 'home'
        (home / '.claude' / 'sessions').mkdir(parents=True)
        me = os.getpid()
        for sid, extra in (('live', {'procStart': sessions.process_start(me)}), ('reused', {'procStart': '1'}),
                           ('old-file', {}), ('dead', {'pid': 2 ** 22 + 1})):
            (home / '.claude' / 'sessions' / f'{sid}.json').write_text(json.dumps({'pid': me, 'sessionId': sid,
                                                                                  **extra}))
        place = Place(Context.from_environ({'HOME': str(home)}), tmp_path)
        assert sorted(sessions.running(place)) == ['live', 'old-file']


def describe_legacy_sessions():
    def it_keeps_a_subfolders_sessions_and_leaves_a_sibling_workspace_out(tmp_path):
        home, root = tmp_path / 'home', workspace(tmp_path / 'root', 'root')
        sibling, sub = workspace(tmp_path / 'root-ue', 'sib'), root / 'sub'
        sub.mkdir()
        place = Place(Context.from_environ({'HOME': str(home)}), root)
        place.project.mkdir(parents=True)
        for cwd in (sibling, sub):
            folder = place.projects / (place.project.name + '-' + cwd.name)
            folder.mkdir()
            (folder / f'{cwd.name}.jsonl').write_text(json.dumps({'type': 'user', 'uuid': 'u1', 'cwd': str(cwd)}) + '\n')
        assert [s.id for s in sessions.every(place, True)] == ['sub']


def describe_read_conf():
    def it_reads_an_empty_config_where_there_is_none(tmp_path):
        assert read_conf(tmp_path) == {}

    def it_gives_the_workspace_keys_their_short_names(tmp_path):
        assert read_conf(workspace(tmp_path, 'ws'))['name'] == 'ws'
