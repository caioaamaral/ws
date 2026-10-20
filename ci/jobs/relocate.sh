#!/usr/bin/env bash
# `ws claude relocate` and `ws claude rename` on a sandbox (a fake HOME with a Claude project folder of made-up
# transcripts, and a workspace moved on disk): the project folder moves (merged when the target exists), only the
# records' `cwd` change, the registry's absolute bounds and handoff follow, --dry-run changes nothing,
# --rename-sessions maps the names to <name>[/<package>][:<topic>], running sessions are refused, a second run and a
# new root inside the old one change nothing more.
set -uo pipefail
wc=$WS_TOOL/lib/ws/ws-claude
[[ -f $wc ]] || { echo "   missing $wc"; exit 1; }
sandbox=$(mktemp -d)
trap 'rm -rf "$sandbox"' EXIT
export HOME=$sandbox/home XDG_STATE_HOME=$sandbox/state
unset WS_TARGET WS_ACTIVE WS_ROOT CLAUDE_PROJECT_DIR CLAUDE_CODE_SESSION_ID
cd "$sandbox" || exit 1
mkdir -p "$HOME/.claude/sessions"

python3 - "$wc" "$sandbox" <<'EOF'
import json, os, re, subprocess, sys
from pathlib import Path

wc, sandbox = sys.argv[1], Path(sys.argv[2])
home = Path(os.environ['HOME'])
projects = home / '.claude' / 'projects'
failures = []


def check(ok, what):
    if not ok:
        failures.append(what)


def encode(path):
    return re.sub(r'[^A-Za-z0-9]', '-', str(path))


def run(*args, cwd=None, root=None):
    env = {k: v for k, v in os.environ.items() if k not in ('WS_TARGET', 'WS_ACTIVE', 'CLAUDE_PROJECT_DIR')}
    if root:  # every input ws-claude resolves a workspace from: the sandbox's workspace only
        env.update(WS_TARGET=str(root), WS_ACTIVE=str(root), WS_ROOT=str(root))
    result = subprocess.run(['python3', wc, *args], capture_output=True, text=True, cwd=cwd or sandbox, env=env)
    return result.returncode, result.stdout + result.stderr


def make_workspace(old, new, name):
    """A workspace that was at `old` and now is at `new`, with its Claude project folder still keyed by `old`."""
    new.mkdir(parents=True)
    (new / '.ws').mkdir()
    (new / '.ws' / 'config').write_text(f'[workspace]\n\tname = {name}\n\tkind = autoproj\n')
    (new / '.claude').mkdir()
    registry = {
        'entrypoints': {'ws-robots': {'id': 'e-ws', 'scope': 'workspace'},
                        'ws-robots/foo_bar': {'id': 'e-foo', 'scope': 'foo_bar'}},
        'forks': {'f-ws': {'name': 'ws:topic', 'entrypoint': 'ws-robots',
                           'paths': [f'{old}/docs/**', 'src/x/**', '/elsewhere/**'],
                           'handoff': '~' + str(old)[len(str(home)):] + '/.claude/handoffs/h.md'},
                  'f-foo': {'name': 'foo-bar:deck', 'entrypoint': 'ws-robots/foo_bar'}}}
    (new / '.claude' / 'sessions.json').write_text(json.dumps(registry, indent=2))
    folder = projects / encode(old)
    (folder / 'f-ws' / 'subagents').mkdir(parents=True)
    (folder / 'memory').mkdir()
    (folder / 'memory' / 'MEMORY.md').write_text('old memory\n')
    for sid, title in (('e-ws', 'ws-robots'), ('e-foo', 'ws-robots/foo_bar'), ('f-ws', 'ws:topic'),
                       ('f-foo', 'foo-bar:deck')):
        records = [
            {'type': 'user', 'uuid': sid + '-1', 'cwd': str(old), 'sessionId': sid,
             'message': {'role': 'user', 'content': f'look at {old}/src and cwd {old}'},
             'serverClassifierContext': {'context': {'git_state': {'cwd': f'{old}/src/foo_bar'}}}},
            {'type': 'assistant', 'uuid': sid + '-2', 'cwd': f'{old}/scratchpads', 'sessionId': sid,
             'message': {'role': 'assistant', 'content': [{'type': 'text', 'text': f'"cwd": "{old}"'}]}},
            {'type': 'system', 'cwd': '/unrelated', 'sessionId': sid},
            {'type': 'custom-title', 'customTitle': title, 'sessionId': sid}]
        path = folder / f'{sid}.jsonl'
        path.write_text(''.join(json.dumps(r, separators=(',', ':')) + '\n' for r in records))
        os.utime(path, (1_700_000_000, 1_700_000_000))
    (folder / 'f-ws' / 'subagents' / 'agent-1.jsonl').write_text(
        json.dumps({'type': 'user', 'cwd': str(old), 'message': {'content': str(old)}}, separators=(',', ':')) + '\n')
    return folder


def snapshot(*roots):
    return {str(p): p.read_bytes() for root in roots for p in sorted(Path(root).rglob('*')) if p.is_file()}


def records(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def title(path):
    return [r for r in records(path) if r.get('type') == 'custom-title'][-1]['customTitle']


# --- a workspace moved from ~/ws/robots to ~/ws/moved; the new project folder already exists (merge)
old, new = home / 'ws' / 'robots', home / 'ws' / 'moved'
source = make_workspace(old, new, 'demo')
target = projects / encode(new)
(target / 'memory').mkdir(parents=True)
(target / 'memory' / 'MEMORY.md').write_text('new memory\n')

before = snapshot(projects, new)
code, out = run('relocate', str(old), str(new), '--dry-run', '--rename-sessions')
check(code == 0, f'dry run exits 0 ({out})')
check(snapshot(projects, new) == before, '--dry-run changes nothing')
check('ws-robots -> demo' in out and 'transcripts: cwd rewritten in 13 records of 5 files' in out,
      f'--dry-run prints what it would change ({out})')

(home / '.claude' / 'sessions' / '1.json').write_text(json.dumps(
    {'pid': os.getpid(), 'sessionId': 'f-ws', 'cwd': str(new)}))
code, out = run('relocate', str(old), str(new))
check(code != 0 and 'running' in out, 'relocate refuses while a session of the workspace runs')
check(snapshot(projects, new) == before, 'a refused relocate changes nothing')
(home / '.claude' / 'sessions' / '1.json').unlink()

briefs, requests = new / '.ws' / 'agents' / 'briefs', new / '.ws' / 'agents' / 'requests' / 'ws--topic'
briefs.mkdir(parents=True)
requests.mkdir(parents=True)
(briefs / 'ws--topic.json').write_text(json.dumps({'session': 'ws:topic', 'questions': []}))
(requests / 'r1.md').write_text('---\nfor: ws:topic\nstate: pending\n---\nlook at it\n')
code, out = run('relocate', str(old), str(new), '--rename-sessions')
check(code == 0, f'relocate exits 0 ({out})')
moved = briefs / 'demo--topic.json'
check(moved.exists() and json.loads(moved.read_text())['session'] == 'demo:topic'
      and not (briefs / 'ws--topic.json').exists(), 'a renamed session\'s brief moves in the workspace relocated to')
request = new / '.ws' / 'agents' / 'requests' / 'demo--topic' / 'r1.md'
check(request.exists() and 'for: demo:topic' in request.read_text(), 'and its requests')
check(sorted(p.name for p in source.rglob('*') if p.is_file()) == ['MEMORY.md'],
      'the old project folder keeps only the conflicting file')
check('conflict' in out, 'a conflict is reported')
check((target / 'memory' / 'MEMORY.md').read_text() == 'new memory\n', 'the target wins a conflict')
check((target / 'f-ws' / 'subagents' / 'agent-1.jsonl').exists(), 'subfolders move with the transcripts')
first = records(target / 'f-ws.jsonl')
check(first[0]['cwd'] == str(new) and first[1]['cwd'] == f'{new}/scratchpads', 'top-level cwd rewritten')
check(first[0]['serverClassifierContext']['context']['git_state']['cwd'] == f'{new}/src/foo_bar',
      'nested cwd rewritten')
check(first[2]['cwd'] == '/unrelated', 'a cwd outside the old root stays')
check(str(old) in first[0]['message']['content'] and str(old) in first[1]['message']['content'][0]['text'],
      'message contents are not rewritten')
check(records(target / 'f-ws' / 'subagents' / 'agent-1.jsonl')[0]['cwd'] == str(new), 'subagent transcripts too')
check((target / 'e-ws.jsonl').stat().st_mtime == 1_700_000_000, 'transcripts keep their modification time')
registry = json.loads((new / '.claude' / 'sessions.json').read_text())
fork = registry['forks']['f-ws']
check(fork['paths'] == [f'{new}/docs/**', 'src/x/**', '/elsewhere/**'], f'bounds follow the move ({fork["paths"]})')
check(fork['handoff'] == '~/ws/moved/.claude/handoffs/h.md', f'a ~ handoff follows the move ({fork["handoff"]})')
check(sorted(registry['entrypoints']) == ['demo', 'demo/foo-bar'], 'entrypoints renamed to the scheme')
check(fork['name'] == 'demo:topic' and fork['entrypoint'] == 'demo', 'workspace fork renamed, parent followed')
check(registry['forks']['f-foo']['name'] == 'demo/foo-bar:deck', 'package fork renamed')
check(title(target / 'e-foo.jsonl') == 'demo/foo-bar' and title(target / 'f-foo.jsonl') == 'demo/foo-bar:deck',
      'transcripts get the new titles')
check(records(target / 'f-foo.jsonl')[-1] == {'type': 'agent-name', 'agentName': 'demo/foo-bar:deck',
                                              'sessionId': 'f-foo'}, 'an agent-name record follows the title')
events = [json.loads(line) for day in (new / 'metrics' / 'raw' / 'ws').glob('*.jsonl') for line in day.open()]
check({(e['event'], e['name'], e['workspace']) for e in events} >= {('rename', 'demo:topic', 'demo')},
      f'the renames are events of the workspace relocated to ({events})')
check(not (sandbox / 'metrics').exists(), 'no events where relocate was run from')
code, listing = run('list', root=new)
check('demo/foo-bar:deck' in listing and 'demo:topic' in listing, f'ws claude list shows the new names ({listing})')

after = snapshot(projects, new)
code, out = run('relocate', str(old), str(new), '--rename-sessions')
check(code == 0 and 'cwd rewritten in 0 records' in out and 'already named' in out, f'a second run is a no-op ({out})')
check(snapshot(projects, new) == after, 'a second run changes no file')

# --- rename
code, out = run('rename', 'demo:topic', 'demo:renamed', root=new)
check(code == 0 and title(target / 'f-ws.jsonl') == 'demo:renamed', f'rename a fork ({out})')
code, out = run('rename', 'demo/foo-bar', 'demo/fb', root=new)
registry = json.loads((new / '.claude' / 'sessions.json').read_text())
check(code == 0 and 'demo/fb' in registry['entrypoints'] and registry['forks']['f-foo']['entrypoint'] == 'demo/fb'
      and title(target / 'e-foo.jsonl') == 'demo/fb', f'rename an entrypoint; its forks follow ({out})')
code, out = run('rename', 'demo:renamed', 'demo', root=new)
check(code != 0 and 'exists' in out, 'rename refuses a name taken')
(home / '.claude' / 'sessions' / '2.json').write_text(json.dumps({'pid': os.getpid(), 'sessionId': 'f-ws'}))
code, out = run('rename', 'demo:renamed', 'demo:other', root=new)
check(code != 0 and 'running' in out and title(target / 'f-ws.jsonl') == 'demo:renamed', 'rename refuses a running session')
(home / '.claude' / 'sessions' / '2.json').unlink()

# --- the new root inside the old one (~/ws/grp -> ~/ws/grp/inner)
old, new = home / 'ws' / 'grp', home / 'ws' / 'grp' / 'inner'
make_workspace(old, new, 'inner')
code, out = run('relocate', str(old), str(new))
inner = projects / encode(new)
check(code == 0 and not (projects / encode(old)).exists(), f'nested move: project folder moved ({out})')
check(records(inner / 'f-ws.jsonl')[1]['cwd'] == f'{new}/scratchpads', 'nested move: cwd rewritten once')
check(json.loads((new / '.claude/sessions.json').read_text())['forks']['f-ws']['paths'][0] == f'{new}/docs/**',
      'nested move: bounds rewritten once')
code, out = run('relocate', str(old), str(new))
check(records(inner / 'f-ws.jsonl')[1]['cwd'] == f'{new}/scratchpads' and 'in 0 records' in out,
      'nested move: a second run does not rewrite again')
check(json.loads((new / '.claude/sessions.json').read_text())['entrypoints'].keys() == {'ws-robots', 'ws-robots/foo_bar'},
      'without --rename-sessions, names stay')

if failures:
    print('\n'.join('   FAIL: ' + f for f in failures))
    sys.exit(1)
print('   relocate (--dry-run, --rename-sessions, merge, nested root, second run) and rename checked')
EOF
