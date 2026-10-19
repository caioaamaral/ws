#!/usr/bin/env bash
# Briefs (`ws claude brief`): set, ask, drop and show keep the questions from one call to the next; every write is
# checked; read, answer, delivered and seen for the window; version 1 files read; a rename (`ws claude rename`, or
# /rename followed by the hook) moves the brief and the requests; a /rename to a bad or taken name is refused and
# said once; the SessionStart hook gives every session the brief's instructions.
set -uo pipefail
wc=$WS_TOOL/lib/ws/ws-claude
[[ -f $wc ]] || { echo "   missing $wc"; exit 1; }
sandbox=$(mktemp -d)
trap 'rm -rf "$sandbox"' EXIT
mkdir -p "$sandbox/.claude" "$sandbox/bin" "$sandbox/state"
cp "$CI_DIR/lib/fake-claude" "$sandbox/bin/claude"
mkdir -p "$sandbox/.ws" && git config -f "$sandbox/.ws/config" workspace.name ws
# Every input ws-claude resolves a workspace from points at the sandbox; never at a real workspace.
export PATH=$sandbox/bin:$PATH XDG_STATE_HOME=$sandbox/state WS_TARGET=$sandbox WS_ACTIVE=$sandbox WS_ROOT=$sandbox
unset CLAUDE_PROJECT_DIR
cd "$sandbox" || exit 1
cat > .claude/sessions.json <<'JSON'
{"entrypoints": {"ws": {"id": "e-ws", "scope": "workspace"}},
 "forks": {"f-a": {"name": "ws:a", "entrypoint": "ws", "goal": "the goal of a"},
           "f-b": {"name": "ws:b", "entrypoint": "ws", "goal": "the goal of b"}}}
JSON

status=0
mc() { python3 "$wc" "$@"; }
fail() { echo "   FAIL: $*"; status=1; }
brief=$sandbox/.ws/agents/briefs/ws--a.json
field() { python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print(eval(sys.argv[2]))' "$brief" "$1"; }
export CLAUDE_CODE_SESSION_ID=f-a

# --- the session's side
[[ $(mc brief ask 'Which theme?' --option 'dark=matches the IDE' --option light --recommend dark --link docs/plan.md:42) == q1 ]] \
  || fail 'ask prints the first id'
[[ $(mc brief ask 'Anything else?' --side) == q2 ]] || fail 'ask prints the next id'
mc brief set --done 'the outline' --next 'the build section' >/dev/null || fail 'set'
[[ $(field 'd["goal"]') == 'the goal of a' ]] || fail 'the goal comes from the scope'
[[ $(field 'len(d["questions"])') == 2 ]] || fail 'set keeps the questions asked before it'
[[ $(field 'd["questions"][0]["options"][0]') == "{'label': 'dark', 'detail': 'matches the IDE'}" ]] || fail 'an option with its detail'
mc brief set --next 'the tests' >/dev/null
[[ $(field 'd["done"]') == 'the outline' ]] || fail 'set --next alone keeps done'
mc brief ask 'Bad?' --option x --recommend y >/dev/null 2>&1 && fail 'a recommendation that is not an option is refused'
[[ $(field 'd["questions"][0]["recommended"]') == 0 ]] || fail 'the label recommended is kept as its index'
[[ $(field 'len(d["questions"])') == 2 ]] || fail 'a refused write leaves the file as it was'
mc brief drop Q2 >/dev/null || fail 'drop takes an id in any case'
mc brief drop q9 >/dev/null 2>&1 && fail 'drop refuses an id that is not there'
[[ $(mc brief ask 'A third?') == q3 ]] || fail 'an id dropped is not given again'
mc brief show | grep -q 'q1: Which theme?' || fail 'show lists the questions'
mc brief show --json | python3 -c 'import json,sys; sys.exit(json.load(sys.stdin)["session"] != "ws:a")' || fail 'show --json'
[[ -e $sandbox/.ws/agents/briefs/ws--b.json ]] && fail "a session writes only its own brief"
CLAUDE_CODE_SESSION_ID='' mc brief show >/dev/null 2>&1 && fail 'outside a session, brief asks for --session'

# --- the window's side
out=$(mc brief answer --session ws:a \
  --answers '{"q1": {"text": "Which theme?", "answer": "dark"}, "q3": {"text": "reworded?", "answer": "no"}}')
[[ $out == *'"recorded": ["q1"]'* && $out == *'"skipped": ["q3"]'* ]] || fail "answer records only the question as shown ($out)"
[[ $(field 'd["questions"][0]["answer"]') == dark ]] || fail 'the answer is kept in the brief'
mc brief delivered --session ws:a q1 >/dev/null
[[ $(field '"delivered" in d["questions"][0]') == True ]] || fail 'delivered'
mc brief set --done 'the outline, the theme' >/dev/null
[[ $(field '[q["id"] for q in d["questions"]]') == "['q3']" ]] || fail 'set clears the questions delivered'
out=$(mc brief read "$brief" "$sandbox/nope.json")
python3 -c 'import json,sys; r=json.loads(sys.argv[1]); sys.exit(not (r[0]["ok"] and r[0]["brief"]["session"] == "ws:a" and not r[1]["ok"]))' "$out" \
  || fail "read checks each file ($out)"
mc brief seen --session ws:a >/dev/null && [[ $(field 'bool(d.get("read"))') == True ]] || fail 'seen'
mc brief ask 'Again?' >/dev/null && [[ $(field '"read" in d') == False ]] || fail 'a new question clears seen'
v1=$sandbox/v1.json
echo '{"version": 1, "session": "ws:old", "brief": {"goal": "g", "done": "d", "next": "n"}, "questions": [{"id": "q1", "text": "T?"}], "answered": false}' > "$v1"
mc brief read "$v1" | python3 -c 'import json,sys; b=json.load(sys.stdin)[0]["brief"]; sys.exit(not (b["version"] == 2 and b["done"] == "d" and b["questions"][0]["text"] == "T?"))' \
  || fail 'a version 1 brief is read as version 2'

# --- rename moves the brief, and the session's requests
unset CLAUDE_CODE_SESSION_ID
mc request ws:a 'a request for a' >/dev/null || fail 'a request for the session to rename'
mc rename ws:a ws:renamed | grep -q brief || fail 'rename says it moved the brief'
req=$(ls "$sandbox"/.ws/agents/requests/ws--renamed/*.md 2>/dev/null | head -1)
[[ -n $req && ! -d $sandbox/.ws/agents/requests/ws--a ]] || fail 'rename moves the requests folder'
grep -qx 'for: ws:renamed' "${req:-/dev/null}" || fail "rename rewrites the requests' for"
moved=$sandbox/.ws/agents/briefs/ws--renamed.json
[[ -e $moved && ! -e $brief ]] || fail 'rename moves the brief'
python3 -c 'import json,sys; sys.exit(json.load(open(sys.argv[1]))["session"] != "ws:renamed")' "$moved" || fail 'rename rewrites session'

# --- /rename followed by the hook, the start notice
python3 - "$wc" <<'EOF' || status=1
import contextlib, importlib.machinery, importlib.util, io, json, os, sys
from pathlib import Path

loader = importlib.machinery.SourceFileLoader('ws_claude', sys.argv[1])
spec = importlib.util.spec_from_loader('ws_claude', loader)
mc = importlib.util.module_from_spec(spec)
loader.exec_module(mc)
if str(mc.ROOT) != os.path.normpath(os.environ['WS_TARGET']):
    sys.exit(f'   FAIL: ws-claude resolved {mc.ROOT}, not the sandbox: stopping before it writes anything')
failures = []


def check(ok, what):
    if not ok:
        failures.append(what)


def hook(session, event):
    out = io.StringIO()
    sys.stdin = io.StringIO(json.dumps({'session_id': session, 'hook_event_name': event}))
    with contextlib.redirect_stdout(out):
        mc.cmd_peers(type('A', (), {'hook': True, 'session': None})())
    return json.loads(out.getvalue())['hookSpecificOutput']['additionalContext'] if out.getvalue() else ''


root = mc.ROOT
names = {'f-renamed': 'ws:renamed', 'f-b': 'ws:b'}
mc.running_sessions = lambda: {sid: {'cwd': str(root), 'status': 'idle', 'name': name, 'nameSource': 'user'}
                               for sid, name in names.items()}
check(mc.BRIEF_NOTICE in hook('f-b', 'SessionStart'), 'SessionStart gives the brief instructions')
# What the trials taught the instructions (t5 7.5, 7.6, 7.9): ask in the brief, not with Claude Code's question tool;
# a side answer never goes into done; every question of the reply goes in the brief, after its last one.
for needle in ('AskUserQuestion', 'a side answer is never written into done', 'Every question your reply asks',
               "after your reply's last question", 'never edit its file'):
    check(needle in mc.BRIEF_NOTICE, f'the instructions say: {needle}')
check(len(mc.BRIEF_NOTICE) < 1800, f'the instructions stay short ({len(mc.BRIEF_NOTICE)} characters)')
check(mc.BRIEF_NOTICE not in hook('f-b', 'UserPromptSubmit'), 'not again on each prompt')
registry = mc.load_registry()
registry['forks']['f-renamed'] = registry['forks'].pop(next(i for i, f in registry['forks'].items() if f['name'] == 'ws:renamed'))
mc.save_registry(registry)
names['f-renamed'] = 'ws:after-rename'
hook('f-renamed', 'UserPromptSubmit')
check(mc.load_registry()['forks']['f-renamed']['name'] == 'ws:after-rename', '/rename is followed in the registry')
check((root / '.ws/agents/briefs/ws--after-rename.json').exists()
      and not (root / '.ws/agents/briefs/ws--renamed.json').exists(), '/rename moves the brief')
check((root / '.ws/agents/requests/ws--after-rename').is_dir()
      and not (root / '.ws/agents/requests/ws--renamed').exists(), '/rename moves the requests')
events = [json.loads(l) for f in sorted((root / 'metrics/raw/ws').glob('*.jsonl')) for l in f.read_text().splitlines()]
check(any(e['event'] == 'rename' and e.get('name') == 'ws:after-rename' and e.get('old_name') == 'ws:renamed'
          for e in events), '/rename followed by the hook is a rename event, with the old name')
names['f-renamed'] = 'ws:b'
said = hook('f-renamed', 'UserPromptSubmit')
check('was not taken by ws: another session has that name' in said, f'a taken name is refused and said ({said!r})')
check(mc.load_registry()['forks']['f-renamed']['name'] == 'ws:after-rename', 'a refused name leaves the registry')
check('was not taken' not in hook('f-renamed', 'UserPromptSubmit'), 'a refusal is said once')
names['f-renamed'] = 'Not A Name'
check('does not read <entrypoint>:<topic>' in hook('f-renamed', 'UserPromptSubmit'), 'a bad name is refused')
if failures:
    print('\n'.join('   FAIL: ' + f for f in failures))
    sys.exit(1)
EOF

((status)) || echo '   brief set, ask, drop, show, the format check, read, answer, delivered, seen, version 1, rename and /rename checked'
exit $status
