"""A made-up world of Claude Code sessions on the instance of tests/conftest.py, and the `ws claude` cases recorded on
it: the workspace renderer with two entrypoints, forks running, done, never started, a plain session, a fork found
by its first message, a legacy session, briefs, requests, handoffs, and a running session of robots-sim whose bounds
reach into renderer.

`record_claude.py` ran each case with the script `lib/ws/ws-claude` of 68b2cde, before the port, and saved its output in
`recorded/claude/`; `test_claude_recorded.py` runs each with `ws.claude` and compares. Every case starts from a
fresh world, at the time NOW, in UTC, with a terminal 100 columns wide.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

NOW = 1792497600  # 2026-10-20T12:00:00Z
DAY = 86400

E_WS = 'e0000000-0000-4000-8000-000000000001'      # entrypoint renderer
E_PKG = 'e0000000-0000-4000-8000-000000000002'     # entrypoint renderer/shadows, tagged sh
F_DOCS = 'f0000000-0000-4000-8000-000000000001'    # renderer:docs, running busy, goal and paths, a handoff
F_LIGHT = 'f0000000-0000-4000-8000-000000000002'   # sh:light, running idle, no goal, the rule's paths
F_PLANS = 'f0000000-0000-4000-8000-000000000003'   # renderer:plans, running waiting, overlaps renderer:docs
F_OLD = 'f0000000-0000-4000-8000-000000000004'     # renderer:old, done, not running, stale
F_NEW = 'f0000000-0000-4000-8000-000000000005'     # renderer:new, recorded, no transcript, not running
S_NOTES = 'a0000000-0000-4000-8000-000000000001'   # a plain session named notes
S_GUESS = 'a0000000-0000-4000-8000-000000000002'   # a session that began as entrypoint renderer: an inferred fork
S_LEGACY = 'b0000000-0000-4000-8000-000000000001'  # started in renderer/docs, a folder of the workspace
R_RENDER = 'c0000000-0000-4000-8000-000000000001'  # robots-sim:render, running, its bounds inside renderer/docs
# The process of every running session: past any pid_max, so no real process has it; the runs make os.kill take it
# for alive.
PID = 99999999
SIZE = 20000  # every transcript's size in bytes


def encode(path: Path | str) -> str:
    return re.sub(r'[^A-Za-z0-9]', '-', str(path))


def stamp(seconds: float) -> str:
    import datetime as dt
    return dt.datetime.fromtimestamp(seconds, dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.000Z')


def user(uid: str, cwd: Path, text, at: float) -> dict:
    return {'type': 'user', 'uuid': uid, 'cwd': str(cwd), 'timestamp': stamp(at),
            'message': {'role': 'user', 'content': text}}


def assistant(uid: str, cwd: Path, at: float, tools=(), usage=None) -> dict:
    content = [{'type': 'text', 'text': 'ok'}] + [
        {'type': 'tool_use', 'id': f'tu-{uid}-{n}', 'name': name, 'input': data} for n, (name, data) in enumerate(tools)]
    message = {'role': 'assistant', 'content': content}
    if usage:
        message['usage'] = usage
    return {'type': 'assistant', 'uuid': uid, 'cwd': str(cwd), 'timestamp': stamp(at), 'message': message}


def title(name: str, sid: str) -> dict:
    return {'type': 'custom-title', 'customTitle': name, 'sessionId': sid}


def transcript(path: Path, records: list[dict], mtime: float) -> None:
    """A transcript of SIZE bytes, whatever the length of the paths in it: a last record pads it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    text = ''.join(json.dumps(r) + '\n' for r in records)
    pad = SIZE - len(text.encode()) - len('{"type": "pad", "text": ""}\n')
    assert pad >= 0, f'{path.name} is over {SIZE} bytes'
    path.write_text(text + json.dumps({'type': 'pad', 'text': 'x' * pad}) + '\n')
    os.utime(path, (mtime, mtime))


def frontmatter(fields: dict, body: str) -> str:
    return '---\n' + ''.join(f'{k}: {v}\n' for k, v in fields.items()) + '---\n' + body


def build(home: Path) -> dict:
    """The world under `home` (the instance of conftest at home/ws). Returns the paths the cases name."""
    ws = home / 'ws'
    root = ws / 'renderer'
    robots = ws / 'robots' / 'robots-sim'
    claude = home / '.claude'
    projects = claude / 'projects'
    project = projects / encode(root)

    # the package and its rule, whose paths are the entrypoint renderer/shadows' bounds
    (root / 'src' / 'shadows').mkdir(parents=True)
    rules = root / '.claude' / 'rules'
    rules.mkdir(parents=True)
    (rules / 'shadows.md').write_text('---\npaths:\n  - "src/shadows/**"\n  - "docs/shadows/**"\n---\n\n# shadows\n')
    (root / 'CLAUDE.md').write_text('# renderer\n\n@docs/guide.md\n')
    (root / 'docs').mkdir()
    (root / 'docs' / 'guide.md').write_text('# guide\n' + 'x' * 400 + '\n')
    (claude / 'CLAUDE.md').parent.mkdir(parents=True, exist_ok=True)
    (claude / 'CLAUDE.md').write_text('# user\n')
    (claude / 'rules').mkdir()
    (claude / 'rules' / 'always.md').write_text('# always\n')
    memory = project / 'memory'
    memory.mkdir(parents=True)
    (memory / 'MEMORY.md').write_text('- [Style](style.md) — how to write\n- [Gone](gone.md) — a missing file\n')
    (memory / 'style.md').write_text('style\n')

    # transcripts: the entrypoints' setups, then each fork's copy of its entrypoint's and its own messages
    setup_ws = [user('u-ws-1', root, 'This conversation sets up `renderer`...', NOW - 9 * DAY),
                assistant('a-ws-1', root, NOW - 9 * DAY, usage={'input_tokens': 10})]
    setup_pkg = [user('u-pkg-1', root, 'This conversation sets up `renderer/shadows`...', NOW - 8 * DAY),
                 assistant('a-pkg-1', root, NOW - 8 * DAY)]
    transcript(project / f'{E_WS}.jsonl', setup_ws + [title('renderer', E_WS)], NOW - 9 * DAY)
    transcript(project / f'{E_PKG}.jsonl', setup_pkg + [title('renderer/shadows', E_PKG)], NOW - 8 * DAY)
    reads = [('Read', {'file_path': str(root / 'docs' / 'guide.md')}),
             ('Read', {'file_path': str(root / 'docs' / 'guide.md')}),
             ('Read', {'file_path': str(memory / 'style.md')}),
             ('Edit', {'file_path': str(root / 'docs' / 'index.md')}),
             ('Write', {'file_path': str(memory / 'notes.md')}),
             ('Skill', {'skill': 'ws:wrap-up'})]
    transcript(project / f'{F_DOCS}.jsonl', setup_ws + [
        user('u-docs-1', root, 'Rewrite the docs index', NOW - 2 * 3600),
        {'type': 'attachment', 'timestamp': stamp(NOW - 2 * 3600), 'attachment': {
            'type': 'instructions', 'files': [{'type': 'Project', 'path': str(root / 'CLAUDE.md'), 'content': 'y' * 80}]}},
        {'type': 'attachment', 'timestamp': stamp(NOW - 2 * 3600), 'attachment': {
            'type': 'nested_memory', 'path': str(rules / 'shadows.md'), 'content': {'content': 'z' * 8000}}},
        assistant('a-docs-1', root, NOW - 3600, tools=reads, usage={
            'input_tokens': 1200, 'cache_creation_input_tokens': 300, 'cache_read_input_tokens': 40000}),
        title('renderer:docs', F_DOCS)], NOW - 600)
    transcript(project / f'{F_LIGHT}.jsonl', setup_pkg + [
        user('u-light-1', root, [{'type': 'text', 'text': 'Make the light   pass faster'}], NOW - 5 * 3600),
        title('sh:light', F_LIGHT)], NOW - 3 * 3600)
    transcript(project / f'{F_PLANS}.jsonl', setup_ws + [
        user('u-plans-1', root, 'Plan the docs plans', NOW - 30 * 3600), title('renderer:plans', F_PLANS)],
        NOW - 26 * 3600)
    transcript(project / f'{F_OLD}.jsonl', setup_ws + [
        user('u-old-1', root, 'An old task', NOW - 20 * DAY), title('renderer:old', F_OLD)], NOW - 20 * DAY)
    transcript(project / f'{S_NOTES}.jsonl', [
        user('u-notes-1', root, 'Take notes', NOW - 1 * DAY), title('notes', S_NOTES)], NOW - 1 * DAY)
    transcript(project / f'{S_GUESS}.jsonl', setup_ws + [
        user('u-guess-1', root, '<command-name>/clear</command-name>', NOW - 4 * DAY),
        user('u-guess-2', root, 'A fork made by hand', NOW - 4 * DAY)], NOW - 4 * DAY)
    transcript(projects / encode(root / 'docs') / f'{S_LEGACY}.jsonl', [
        user('u-legacy-1', root / 'docs', 'Started in docs', NOW - 40 * DAY)], NOW - 40 * DAY)
    robots_project = projects / encode(robots)
    transcript(robots_project / f'{R_RENDER}.jsonl', [
        user('u-render-1', robots, 'Render the robot docs', NOW - 3600), title('robots-sim:render', R_RENDER)],
        NOW - 1200)

    # the registries
    registry = {
        'entrypoints': {
            'renderer': {'id': E_WS, 'scope': 'workspace', 'created': '2026-10-11T12:00:00',
                         'refresh_requests': [{'reason': 'the setup prompt changed', 'by': 'renderer:docs',
                                               'at': '2026-10-19T10:00:00'}]},
            'renderer/shadows': {'id': E_PKG, 'scope': 'shadows', 'created': '2026-10-12T12:00:00', 'tag': 'sh'},
        },
        'forks': {
            F_DOCS: {'name': 'renderer:docs', 'entrypoint': 'renderer', 'created': '2026-10-20T09:00:00',
                     'goal': 'Rewrite the docs index', 'paths': ['docs/**', 'README.md'],
                     'handoff': '.ws/agents/handoffs/docs.md', 'prompt': 'Rewrite the docs index'},
            F_LIGHT: {'name': 'sh:light', 'entrypoint': 'renderer/shadows', 'created': '2026-10-20T06:00:00'},
            F_PLANS: {'name': 'renderer:plans', 'entrypoint': 'renderer', 'created': '2026-10-19T06:00:00',
                      'goal': 'Plan the docs plans', 'paths': ['docs/plans/**']},
            F_OLD: {'name': 'renderer:old', 'entrypoint': 'renderer', 'created': '2026-09-30T12:00:00',
                    'goal': 'An old task', 'status': 'done', 'done': '2026-10-01'},
            F_NEW: {'name': 'renderer:new', 'entrypoint': 'renderer', 'created': '2026-10-20T11:00:00',
                    'goal': 'Not started yet'},
        },
    }
    (root / '.claude' / 'sessions.json').write_text(json.dumps(registry, indent=2, sort_keys=True) + '\n')
    (robots / '.claude').mkdir(parents=True, exist_ok=True)
    (robots / '.claude' / 'sessions.json').write_text(json.dumps({'entrypoints': {}, 'forks': {
        R_RENDER: {'name': 'robots-sim:render', 'entrypoint': None, 'created': '2026-10-20T11:00:00',
                   'goal': 'Render the robot docs', 'paths': [f'{root}/docs/**', 'src/**']}}}, indent=2) + '\n')

    # the running sessions, as Claude Code writes them
    running = claude / 'sessions'
    running.mkdir(parents=True)
    for n, (sid, cwd, status, extra) in enumerate((
            (F_DOCS, root, 'busy', {'name': 'renderer:docs', 'nameSource': 'user'}),
            (F_LIGHT, root, 'idle', {}),
            (F_PLANS, root, 'waiting', {'waitingFor': 'permission', 'name': 'renderer:plans', 'nameSource': 'user'}),
            (R_RENDER, robots, 'busy', {}))):
        (running / f'{n}.json').write_text(json.dumps({
            'pid': PID, 'sessionId': sid, 'cwd': str(cwd), 'status': status,
            'statusUpdatedAt': (NOW - 60 * (n + 1)) * 1000, **extra}))

    # briefs: version 2 for renderer:docs, a hand-written version 1 for sh:light, a broken one
    briefs = root / '.ws' / 'agents' / 'briefs'
    briefs.mkdir(parents=True)
    (briefs / 'renderer--docs.json').write_text(json.dumps({
        'version': 2, 'session': 'renderer:docs', 'goal': 'Rewrite the docs index', 'done': 'The index drafted.',
        'next': 'Waits for your pick of the layout.', 'updated': '2026-10-20T11:00:00Z', 'lastId': 3,
        'questions': [
            {'id': 'q2', 'text': 'Which layout?', 'asked': '2026-10-20T10:00:00Z',
             'options': [{'label': 'Flat'}, {'label': 'By role', 'detail': 'one folder per role'}],
             'recommended': 1, 'link': 'docs/index.md:3'},
            {'id': 'q3', 'text': 'Keep the old page?', 'asked': '2026-10-20T10:30:00Z', 'side': True,
             'answer': 'Yes', 'answered': '2026-10-20T10:40:00Z', 'delivered': '2026-10-20T10:41:00Z'}]},
        indent=2) + '\n')
    (briefs / 'sh--light.json').write_text(json.dumps({
        'version': 1, 'session': 'sh:light', 'brief': {'goal': 'light', 'done': 'started', 'next': 'measure'},
        'answered': False, 'questions': [{'id': 'q1', 'text': 'Which GPU?'}]}) + '\n')
    os.utime(briefs / 'sh--light.json', (NOW - 3600, NOW - 3600))
    (briefs / 'broken.json').write_text('{"version": 2,\n')

    # requests
    requests = root / '.ws' / 'agents' / 'requests'
    for folder, rid, fields, body in (
            ('renderer--plans', '20261020T080000Z-aaaa',
             {'for': 'renderer:plans', 'from': 'renderer:docs', 'asked': '2026-10-20T08:00:00Z', 'state': 'pending',
              'now': 'false', 'title': 'Link the plans from the index'}, 'Link the plans from the index\n'),
            ('renderer--plans', '20261020T070000Z-bbbb',
             {'for': 'renderer:plans', 'from': 'null', 'asked': '2026-10-20T07:00:00Z', 'state': 'taken',
              'now': 'true', 'title': 'Number the plans', 'taken': '2026-10-20T07:05:00Z', 'taken_by': F_PLANS},
             'Number the plans\n\nfrom one\n'),
            ('renderer--plans', '20261001T070000Z-cccc',
             {'for': 'renderer:plans', 'from': 'renderer:docs', 'asked': '2026-10-01T07:00:00Z', 'state': 'done',
              'now': 'false', 'title': 'Old', 'done': '2026-10-02T07:00:00Z'}, 'Old\n'),
            ('sh--light', '20261020T090000Z-dddd',
             {'for': 'sh:light', 'from': '"robots-sim:render"', 'asked': '2026-10-20T09:00:00Z', 'state': 'pending',
              'now': 'false', 'title': '"A title: with a colon"'}, 'A title: with a colon\n')):
        (requests / folder).mkdir(parents=True, exist_ok=True)
        (requests / folder / f'{rid}.md').write_text(frontmatter(fields, body))

    # handoffs: the role's folder and the legacy one
    handoffs = root / '.ws' / 'agents' / 'handoffs'
    handoffs.mkdir(parents=True)
    (handoffs / 'README.md').write_text('# Handoffs\n')
    (handoffs / 'docs.md').write_text(frontmatter(
        {'from': 'renderer', 'for': 'renderer:docs', 'entrypoint': 'renderer', 'topic': 'docs',
         'goal': 'Rewrite the docs index', 'paths': '["docs/**", "README.md"]', 'asked': '2026-10-20T08:30:00Z',
         'state': 'started', 'started': '2026-10-20T09:00:00Z'}, '# Handoff: Rewrite the docs index\n'))
    (handoffs / 'review.md').write_text(frontmatter(
        {'from': 'renderer:docs', 'for': 'renderer:review', 'entrypoint': 'renderer', 'topic': 'review',
         'goal': 'Review the index', 'paths': '["docs/**"]', 'asked': '2026-10-20T11:00:00Z', 'state': 'pending'},
        '# Handoff: Review the index\n\nRead docs/index.md and review it.\n'))
    (handoffs / 'shadows-tune.md').write_text(frontmatter(
        {'from': 'sh:light', 'for': 'tuner', 'entrypoint': 'renderer/shadows', 'topic': 'tune',
         'goal': 'Tune the shadows', 'paths': '[]', 'asked': '2026-10-20T10:00:00Z', 'state': 'taken',
         'taken': '2026-10-20T10:05:00Z', 'taken_by': 'window'}, '# Handoff: Tune the shadows\n'))
    legacy = root / '.claude' / 'handoffs'
    legacy.mkdir(parents=True)
    (legacy / 'ws-old.md').write_text('# Handoff: written by hand\n\nNo frontmatter.\n')
    (legacy / 'cleanup.md').write_text(frontmatter(
        {'for': 'renderer:cleanup', 'entrypoint': 'renderer', 'topic': 'cleanup', 'goal': 'Clean up',
         'state': 'declined', 'declined': '2026-10-19T00:00:00Z'}, '# Handoff: Clean up\n'))
    return {'root': root, 'robots': robots, 'briefs': briefs}


# Each case: (name, argv after `claude`, environment added, stdin, files to show after it ran, relative to renderer).
# The environment always has HOME, TZ=UTC, COLUMNS=100, and WS_TARGET=<renderer> unless the case sets it to ''.
CASES = [
    ('help', ['--help'], {}, None, []),
    ('no-command', [], {}, None, []),
    *[(f'help-{"-".join(words)}', [*words, '--help'], {}, None, []) for words in (
        ['list'], ['entrypoint'], ['entrypoint', 'add'], ['entrypoint', 'tag'], ['entrypoint', 'remove'],
        ['refresh'], ['fork'], ['request'], ['handoff'], ['scope'], ['brief'], ['brief', 'set'], ['brief', 'ask'],
        ['brief', 'drop'], ['brief', 'show'], ['brief', 'read'], ['brief', 'answer'], ['brief', 'delivered'],
        ['brief', 'seen'], ['peers'], ['inbox'], ['resume'], ['context'], ['rm'], ['rename'], ['relocate'],
        ['prune'])],
    ('list', ['list'], {}, None, []),
    ('list-stale', ['ls', '--stale'], {}, None, []),
    ('list-all', ['list', '--all'], {'WS_TARGET': ''}, None, []),
    ('list-json', ['list', '--json'], {}, None, []),
    ('list-json-all', ['list', '--json', '--all'], {'WS_TARGET': ''}, None, []),
    ('no-workspace', ['list'], {'WS_TARGET': ''}, None, []),
    ('bad-option', ['list', '--frob'], {}, None, []),
    ('request-list', ['request', '--list'], {}, None, []),
    ('request-list-json', ['request', '--list', '--json'], {}, None, []),
    ('request-two-actions', ['request', '--done', 'x', '--take', 'y'], {}, None, []),
    ('request-missing', ['request', '--done', '20261020T000000Z-zzzz'], {}, None, []),
    ('request-to-entrypoint', ['request', 'renderer', 'do it'], {}, None, []),
    ('request-done', ['request', '--done', '20261020T080000Z-aaaa'], {}, None,
     ['.ws/agents/requests/renderer--plans/20261020T080000Z-aaaa.md']),
    ('request-take-taken', ['request', '--take', '20261020T070000Z-bbbb'], {}, None, []),
    ('request-new', ['request', 'renderer:old', 'Look at the old task'], {}, None, []),
    ('request-prune-check', ['request', '--prune', '--check'], {}, None, []),
    ('handoff-list', ['handoff', '--list'], {}, None, []),
    ('handoff-list-json', ['handoff', '--list', '--json'], {}, None, []),
    ('handoff-take', ['handoff', '--take', 'review', '--by', 'window'], {}, None,
     ['.ws/agents/handoffs/review.md']),
    ('handoff-decline', ['handoff', '--decline', 'shadows-tune', '--reason', 'not now'], {}, None,
     ['.ws/agents/handoffs/shadows-tune.md']),
    ('handoff-none', ['handoff', '--take', 'nope'], {}, None, []),
    ('brief-show', ['brief', 'show', '--session', 'renderer:docs'], {}, None, []),
    ('brief-show-json', ['brief', 'show', '--json', '--session', 'renderer:docs'], {}, None, []),
    ('brief-show-v1', ['brief', 'show', '--session', 'sh:light'], {}, None, []),
    ('brief-read', ['brief', 'read', '.ws/agents/briefs/renderer--docs.json', '.ws/agents/briefs/sh--light.json',
                    '.ws/agents/briefs/broken.json', '.ws/agents/briefs/none.json'], {}, None, []),
    ('brief-ask', ['brief', 'ask', 'Which name?', '--option', 'a=the first', '--option', 'b', '--recommend', 'b',
                   '--link', 'docs/index.md'], {'CLAUDE_CODE_SESSION_ID': F_DOCS}, None,
     ['.ws/agents/briefs/renderer--docs.json']),
    ('brief-set', ['brief', 'set', '--done', 'Index done.', '--next', 'Review.'], {'CLAUDE_CODE_SESSION_ID': F_DOCS},
     None, ['.ws/agents/briefs/renderer--docs.json']),
    ('brief-answer', ['brief', 'answer', '--session', 'renderer:docs', '--answers',
                      '{"q2": {"text": "Which layout?", "answer": "Flat"}, "q9": {"text": "x", "answer": "y"}}'],
     {}, None, ['.ws/agents/briefs/renderer--docs.json']),
    ('brief-drop-missing', ['brief', 'drop', 'Q2', 'q7', '--session', 'renderer:docs'], {}, None, []),
    ('brief-outside', ['brief', 'show'], {}, None, []),
    ('peers', ['peers', 'renderer:docs'], {}, None, []),
    ('peers-light', ['peers', 'sh:light'], {}, None, []),
    ('scope-show', ['scope', 'renderer:docs'], {}, None, []),
    ('scope-add', ['scope', 'sh:light', '--goal', 'Light faster', '--paths', 'bench/**'], {}, None, []),
    ('scope-drop-unknown', ['scope', 'renderer:docs', '--drop-paths', 'nope/**'], {}, None, []),
    ('scope-entrypoint', ['scope', 'renderer', '--goal', 'x'], {}, None, []),
    ('scope-done', ['scope', 'renderer:docs', '--done'], {}, None,
     ['archived/README.md', 'archived/.ws/agents/handoffs/docs.md']),
    ('hook-peers-start', ['peers', '--hook'], {}, {'session_id': F_DOCS, 'hook_event_name': 'SessionStart'}, []),
    ('hook-peers-start-light', ['peers', '--hook'], {}, {'session_id': F_LIGHT, 'hook_event_name': 'SessionStart'},
     []),
    ('hook-peers-prompt', ['peers', '--hook'], {}, {'session_id': F_LIGHT, 'hook_event_name': 'UserPromptSubmit'},
     []),
    ('hook-peers-done', ['peers', '--hook'], {}, {'session_id': F_OLD, 'hook_event_name': 'UserPromptSubmit'}, []),
    ('hook-peers-entrypoint', ['peers', '--hook'], {}, {'session_id': E_WS, 'hook_event_name': 'SessionStart'}, []),
    ('hook-request', ['request', '--hook'], {}, {'session_id': F_PLANS, 'hook_event_name': 'SessionStart'},
     ['.ws/agents/requests/renderer--plans/20261020T080000Z-aaaa.md']),
    ('hook-request-light', ['request', '--hook'], {}, {'session_id': F_LIGHT, 'hook_event_name': 'SessionStart'},
     []),
    ('hook-refresh', ['refresh', '--hook'], {}, {'session_id': F_DOCS, 'hook_event_name': 'SessionStart'}, []),
    ('refresh-list', ['refresh'], {}, None, []),
    ('fork-print', ['fork', 'renderer', 'tests', '--goal', 'Add tests', '--paths', 'tests/**', 'src/**', '--print'],
     {}, None, []),
    ('fork-unknown', ['fork', 'nope', 'x'], {}, None, []),
    ('fork-taken', ['fork', 'renderer', 'docs', '--prompt', 'again'], {}, None, []),
    ('fork-extra-word', ['fork', 'renderer', 'x', 'do', 'it'], {}, None, []),
    ('fork-inside', ['fork', 'renderer', 'index', '--prompt', 'Check every link of the index.\nThen fix them.',
                     '--paths', 'docs/**'], {'CLAUDE_CODE_SESSION_ID': F_DOCS}, None,
     ['.ws/agents/handoffs/index.md']),
    ('fork-inside-no-brief', ['fork', 'renderer/shadows', 'tune2'], {'CLAUDE_CODE_SESSION_ID': F_DOCS}, None, []),
    ('fork-inside-handoff', ['fork', 'renderer', 'review', '--handoff', '.ws/agents/handoffs/review.md'],
     {'CLAUDE_CODE_SESSION_ID': F_DOCS}, None, []),
    ('context', ['context', 'renderer:docs'], {}, None, []),
    ('context-unknown', ['context', 'nothing'], {}, None, []),
    ('context-unstarted', ['context', 'renderer:new'], {}, None, []),
    ('rm-unstarted', ['rm', 'renderer:new', '--yes'], {}, None, ['.claude/sessions.json']),
    ('rm-running', ['rm', 'sh:light', '--yes'], {}, None, []),
    ('rename', ['rename', 'renderer:old', 'renderer:older'], {}, None, ['.claude/sessions.json']),
    ('rename-running', ['rename', 'renderer:plans', 'renderer:p'], {}, None, []),
    ('prune-done', ['prune', '--done', '--yes'], {}, None, ['.claude/sessions.json']),
    ('entrypoint-tag', ['entrypoint', 'tag', 'renderer', 'r'], {}, None, ['.claude/sessions.json']),
    ('entrypoint-remove-unknown', ['entrypoint', 'remove', 'nope'], {}, None, []),
    ('relocate-same', ['relocate', '/x', '/x'], {'WS_TARGET': ''}, None, []),
]


def normalize(text: str, home: Path) -> str:
    """The parts of an output that differ from run to run: the home folder and the id of a request just written."""
    text = text.replace(str(home), '<home>').replace(encode(home), '<encoded-home>')
    return re.sub(r'\b2026\d{4}T\d{6}Z-[0-9a-f]{4}\b', lambda m: m.group(0) if m.group(0)[-4:] in (
        'aaaa', 'bbbb', 'cccc', 'dddd', 'zzzz') else '<new-request-id>', text)


def report(code: int, out: str, err: str, shown: dict[str, str | None]) -> str:
    """One case's result as recorded: the exit code, stdout, stderr, then each file shown (absent: `none`)."""
    parts = [f'exit {code}\n', '--- stdout\n', out, '--- stderr\n', err]
    for rel, text in shown.items():
        parts += [f'--- file {rel}\n', 'none\n' if text is None else text]
    return ''.join(parts)
