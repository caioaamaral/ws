#!/usr/bin/env bash
# What tools read and write about the sessions, in a sandbox (a fake HOME with made-up transcripts and running-session
# files, two made-up workspaces): `ws claude list --json` (its fields, the live state from ~/.claude/sessions/, forks
# without a transcript, --all without a workspace); requests (`ws claude request`: the markdown file, its state times,
# --list, --done, --decline, --back, --take with concurrent takers, the SessionStart hook `request --hook`, old closed
# ones deleted, a fork whose goal is done told to decide); `fork --prompt`, `--print`, and the handoff written instead
# of starting Claude from inside a session, whole at once (`ws claude handoff`, `--start`, setups, `fork --handoff`
# marking it started, the goal and paths of its frontmatter as defaults); `rm` of a fork never started; the events
# for claude-metrics in <ws>/metrics/raw/ws/ (fork with the lines it inherits, scope, done, rename, resume, rm); the ws inbox (fork and resume start sessions with it, unless
# claude.channel is off; `inbox` pushes every pending request once, goes on after a broken pass, ignores what is not
# an object; a request reaches a running session whose inbox is alive).
set -uo pipefail
ws=$WS_TOOL/bin/ws
for need in "$ws" "$CI_DIR/lib/fake-claude"; do [[ -e $need ]] || { echo "   missing $need"; exit 1; }; done
status=0
fail() { echo "   FAIL: $*"; status=1; }
sandbox=$(mktemp -d)
trap 'rm -rf "$sandbox"' EXIT
home=$sandbox/home
one=$home/ws/robots-sim two=$home/ws/renderer
mkdir -p "$home/.claude/sessions" "$sandbox/bin" "$one/.claude/handoffs" "$two/.claude"
cp "$CI_DIR/lib/fake-claude" "$sandbox/bin/claude"
for root in "$one" "$two"; do
  mkdir -p "$root/.ws"
  git config -f "$root/.ws/config" workspace.name "${root##*/}"
  git config -f "$root/.ws/config" workspace.kind packages
  git config -f "$root/.ws/config" workspace.group robots
done
# A clean environment: the sandbox HOME and WS_HOME, no workspace and no session from the caller.
sb() { env -i HOME="$home" WS_HOME="$home/ws" PATH="$sandbox/bin:/usr/bin:/bin" TERM=dumb "$@"; }
in_one() { sb WS_TARGET="$one" "$@"; }
mc() { in_one python3 "$ws" claude "$@"; }

# Made-up sessions of robots-sim: an entrypoint, a fork with a transcript (running, waiting), a fork without one, and
# a session of renderer. The running file names this script's own pid, so it is alive, with its real start time.
read -r ep fk unstarted other < <(python3 - "$home" "$one" "$two" "$$" <<'PY'
import json, re, sys
from pathlib import Path
home, one, two, pid = Path(sys.argv[1]), sys.argv[2], sys.argv[3], int(sys.argv[4])
ep, fk, unstarted, other = ('11111111-1111-4111-8111-111111111111', '22222222-2222-4222-8222-222222222222',
                            '33333333-3333-4333-8333-333333333333', '44444444-4444-4444-8444-444444444444')
def transcript(root, sid, uuid, title):
    folder = home / '.claude' / 'projects' / re.sub(r'[^A-Za-z0-9]', '-', root)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f'{sid}.jsonl').write_text(
        json.dumps({'type': 'user', 'uuid': uuid, 'cwd': root, 'timestamp': '2026-10-11T10:00:00Z'}) + '\n'
        + json.dumps({'type': 'custom-title', 'customTitle': title}) + '\n')
transcript(one, ep, 'u-ep', 'robots-sim')
transcript(one, fk, 'u-fk', 'robots-sim:lidar')
transcript(two, other, 'u-other', 'renderer:shadows')
Path(one, '.claude', 'sessions.json').write_text(json.dumps({
    'entrypoints': {'robots-sim': {'id': ep, 'scope': 'workspace'}},
    'forks': {fk: {'name': 'robots-sim:lidar', 'entrypoint': 'robots-sim', 'goal': 'lidar driver',
                   'paths': ['src/lidar/**'], 'created': '2026-10-11T10:00:00'},
              unstarted: {'name': 'robots-sim:fresh', 'entrypoint': 'robots-sim', 'created': '2026-10-11T11:00:00'}}}))
start = Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()[19]
(home / '.claude' / 'sessions' / f'{pid}.json').write_text(json.dumps({
    'pid': pid, 'sessionId': fk, 'cwd': one, 'procStart': start, 'name': 'robots-sim:lidar', 'nameSource': 'user',
    'status': 'waiting', 'waitingFor': 'permission', 'statusUpdatedAt': 1791739297640}))
print(ep, fk, unstarted, other)
PY
)
# Only the sandbox: stop before anything writes if ws resolves another workspace.
resolved=$(in_one python3 "$ws" config workspace.root)
[[ $resolved == "$(readlink -f "$one")" ]] || { echo "   FAIL: ws resolved $resolved, not the sandbox: stopping before it writes anything"; exit 1; }

# --- list --json ---------------------------------------------------------------------------------------------------
check_json() {  # check_json <what> <python expression on d, the parsed output>  (stdin: the JSON)
  python3 -c 'import json, sys; d = json.load(sys.stdin); sys.exit(0 if eval(sys.argv[1]) else 1)' "$2" || fail "$1"
}
out=$(mc list --json) || fail 'list --json runs'
check_json 'list --json: version, generated, one workspace' \
  'd["version"] == 1 and d["generated"].endswith("Z") and [w["name"] for w in d["workspaces"]] == ["robots-sim"]' <<<"$out"
check_json 'list --json: workspace path, group, kind' \
  'd["workspaces"][0]["path"] == "'"$one"'" and d["workspaces"][0]["group"] == "robots" and d["workspaces"][0]["kind"] == "packages"' <<<"$out"
check_json 'list --json: the entrypoint and its session' \
  '(e := d["workspaces"][0]["entrypoints"][0])["name"] == "robots-sim" and e["session"]["kind"] == "entrypoint" and not e["missing"] and e["needsRefresh"] == 0' <<<"$out"
check_json 'list --json: a running fork, waiting, with its file fields' \
  '(f := {s["id"]: s for s in d["workspaces"][0]["entrypoints"][0]["forks"]}["'"$fk"'"])["state"] == "waiting" and f["waitingFor"] == "permission" and f["pid"] == '"$$"' and f["statusUpdatedAt"] == "2026-10-11T17:21:37Z" and f["goal"] == "lidar driver" and f["paths"] == ["src/lidar/**"] and f["pathsDeclared"] and f["transcript"] and f["entrypoint"] == "robots-sim"' <<<"$out"
check_json 'list --json: a fork without a transcript, not running, with its registry date' \
  '(f := {s["id"]: s for s in d["workspaces"][0]["entrypoints"][0]["forks"]}["'"$unstarted"'"])["state"] == "not-running" and not f["transcript"] and f["sizeBytes"] == 0 and f["lastActivity"].endswith("Z") and f["pid"] is None' <<<"$out"
check_json 'list --json: every session object has the contract fields' \
  'all(set(s) >= {"id","name","kind","entrypoint","goal","paths","handoff","done","state","waitingFor","pid","statusUpdatedAt","lastActivity","sizeBytes","pending","peers"} for e in d["workspaces"][0]["entrypoints"] for s in e["forks"] + [e["session"]])' <<<"$out"
out=$(cd / && sb python3 "$ws" claude list --json --all) || fail 'list --json --all runs without a workspace'
check_json 'list --json --all: both workspaces' \
  'sorted(w["name"] for w in d["workspaces"]) == ["renderer", "robots-sim"]' <<<"$out"
check_json 'list --json --all: a session of no entrypoint goes to sessions' \
  '[s["name"] for w in d["workspaces"] if w["name"] == "renderer" for s in w["sessions"]] == ["renderer:shadows"]' <<<"$out"
(cd / && sb python3 "$ws" claude list --json) >/dev/null 2>&1 && fail 'list --json without --all needs a workspace'
mc list | head -1 | grep -q '^NAME' || fail 'list: the text table stays'
out=$(cd / && sb python3 "$ws" claude list --all) || fail 'list --all (text) runs without a workspace'
grep -q '== renderer' <<<"$out" && grep -q '== robots-sim' <<<"$out" || fail "list --all: a table per workspace ($out)"

# --- requests ------------------------------------------------------------------------------------------------------
reqs=$one/.ws/agents/requests/robots-sim--fresh
rid() { sed -n 's/^request \([^ ]*\) .*/\1/p'; }  # the id `request` printed
only_request() { ls "$reqs"/*.md 2>/dev/null | sort | tail -1; }  # the newest: ids sort by time
# A field of a request or handoff file, read here as the format says (not through the package): the frontmatter's
# `key: value` lines, null, true and false, JSON for quoted strings and lists; `body` for the text after it.
field() { python3 - "$1" "$2" <<'PY'
import json, sys
lines = open(sys.argv[1]).read().split('\n')
fields, body = {}, ''
if lines[0] == '---':
    end = lines.index('---', 1)
    for line in lines[1:end]:
        key, _, value = line.partition(':')
        value = value.strip()
        fields[key] = (None if value in ('', 'null') else value == 'true' if value in ('true', 'false')
                       else json.loads(value) if value[0] in '"[{' else value)
    body = '\n'.join(lines[end + 1:])
print(body.strip() if sys.argv[2] == 'body' else fields.get(sys.argv[2]))
PY
}
out=$(mc request robots-sim:fresh $'rename the lidar topic\nand its launch file: both') || fail "request to a fork not running ($out)"
file=$(only_request)
id=$(basename "$file" .md)
[[ $id =~ ^[0-9]{8}T[0-9]{6}Z-[0-9a-f]{4}$ ]] || fail "request id is time-based and sortable (got $id)"
[[ $(field "$file" for) == robots-sim:fresh && $(field "$file" state) == pending && $(field "$file" from) == None ]] ||
  fail 'request file: for, state, from null outside a session'
[[ $(field "$file" title) == 'rename the lidar topic' && $(field "$file" body) == $'rename the lidar topic\nand its launch file: both' ]] ||
  fail 'request file: the title is the first line, the body the text as written'
[[ $(field "$file" asked) =~ ^2[0-9]{3}-[0-9]{2}-[0-9]{2}T[0-9:]{8}Z$ ]] || fail 'request file: asked, in UTC'
head -1 "$file" | grep -qx -- '---' || fail 'request file: a markdown file with frontmatter'
ls -A "$reqs" | grep -v '^\.[^.]*\.lock$' | grep -qv '\.md$' && fail 'request: no temporary file left'
mc request robots-sim x >/dev/null 2>&1 && fail 'request to an entrypoint is refused'
mc request robots-sim:lidar x >/dev/null 2>&1 && fail 'request to a running session is refused (SendMessage reaches it)'
mc request robots-sim:fresh '   ' >/dev/null 2>&1 && fail 'request with no text is refused'
mc request --list | grep -q "^$id  pending  for robots-sim:fresh, from the user: rename" || fail 'request --list'
mc request --list --json | check_json 'request --list --json' 'len(d) == 1 and d[0]["id"] == "'"$id"'" and d[0]["path"] == ".ws/agents/requests/robots-sim--fresh/'"$id"'.md" and d[0]["text"].endswith("both")'
mc list --json | check_json 'list --json: pending count and open requests' \
  '{s["id"]: s for s in d["workspaces"][0]["entrypoints"][0]["forks"]}["'"$unstarted"'"]["pending"] == 1 and [r["id"] for r in d["workspaces"][0]["requests"]] == ["'"$id"'"]'
sleep 1
out=$(mc request robots-sim:fresh 'second' --now) && second=$(rid <<<"$out")
sleep 1
third=$(in_one env CLAUDE_CODE_SESSION_ID="$fk" python3 "$ws" claude request robots-sim:fresh 'third: # not a comment' | rid)
[[ $(field "$reqs/$third.md" from) == robots-sim:lidar ]] || fail 'request from inside a session: from is its name'
[[ $(field "$reqs/$third.md" title) == 'third: # not a comment' ]] || fail 'request: a title with ": " and " #" reads back'
[[ $(field "$reqs/$second.md" now) == True ]] || fail 'request --now recorded'

# the SessionStart hook: the session's requests in its context, the pending ones taken
event="{\"session_id\": \"$unstarted\", \"hook_event_name\": \"SessionStart\"}"
hook=$(echo "$event" | mc request --hook)
python3 -c 'import json, sys; c = json.loads(sys.argv[1])["hookSpecificOutput"]["additionalContext"]; sys.exit(not ("rename the lidar topic" in c and "ws claude request --done '"$id"'" in c and "--decline '"$id"' --reason" in c and "propose" in c and "`robots-sim:lidar`" in c))' "$hook" ||
  fail "request --hook: texts, the --done and --decline commands, the ask to propose first ($hook)"
[[ $(field "$reqs/$id.md" state) == taken && $(field "$reqs/$id.md" taken_by) == "$unstarted" && -n $(field "$reqs/$id.md" taken) ]] ||
  fail 'request --hook marks the request taken, by the session, with the time'
echo "$event" | mc request --hook | grep -q 'rename the lidar topic' || fail 'request --hook: a taken request is shown again at the next start'
[[ -z $(echo "{\"session_id\": \"$fk\"}" | mc request --hook) ]] || fail 'request --hook: nothing for a session without requests'
[[ -z $(echo "$event" | in_one env WS_SETUP=1 python3 "$ws" claude request --hook) ]] || fail 'request --hook quiet in setup'
hook=$(echo "$event" | sb CLAUDE_PROJECT_DIR="$one" "$ws" -C "$one" claude request --hook)
grep -q additionalContext <<<"$hook" || fail 'the hooks.json form: ws -C "$CLAUDE_PROJECT_DIR" claude request --hook'
grep -q 'claude request --hook' "$WS_TOOL/plugins/ws/hooks/hooks.json" || fail 'hooks.json runs request --hook at SessionStart'

# closing, putting back, the times
mc request --back "$id" --reason 'the start failed' | grep -q pending || fail 'request --back of a taken request'
[[ $(field "$reqs/$id.md" state) == pending && $(field "$reqs/$id.md" taken) == None && $(field "$reqs/$id.md" taken_by) == None && $(field "$reqs/$id.md" reason) == 'the start failed' ]] ||
  fail 'request --back: pending, taken and taken_by removed, the reason kept'
mc request --back "$id" >/dev/null 2>&1 && fail 'request --back of a pending request fails'
mc request --take "$id" --by 'pid 42' >/dev/null && [[ $(field "$reqs/$id.md" taken_by) == 'pid 42' ]] || fail 'request --take --by'
mc request --done "$id" | grep -q 'done' || fail 'request --done of a taken request'
[[ -n $(field "$reqs/$id.md" done) ]] || fail 'request --done writes its time'
mc request --done "$id" >/dev/null 2>&1 && fail 'request --done twice fails'
mc request --take "$id" >/dev/null 2>&1 && fail 'request --take of a done request fails'
mc request --decline "$third" --reason 'not this sprint' >/dev/null || fail 'request --decline --reason'
[[ $(field "$reqs/$third.md" state) == declined && -n $(field "$reqs/$third.md" declined) && $(field "$reqs/$third.md" reason) == 'not this sprint' ]] ||
  fail 'request --decline: its time and reason'
mc request --done nope >/dev/null 2>&1 && fail 'request --done of an unknown id fails'
mc request --done "$id" --reason x >/dev/null 2>&1 && fail '--reason goes with --decline or --back only'
mc request --list | grep -q "$id" && fail 'request --list leaves out closed requests'
# four takers at once: exactly one wins, the file names it, the others lose because it is no longer pending. The
# request is the one `request` printed, never the newest file: ids sort by the wall clock, to the second, and a
# closed request whose id sorts later (a clock set back) is planted to show it.
planted=$reqs/29991231T000000Z-ffff.md
printf -- '---\nfor: robots-sim:fresh\nstate: declined\ndeclined: %s\n---\nplanted\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" >"$planted"
race=$(mc request robots-sim:fresh 'race' | rid)
[[ -n $race && $race != "$(basename "$(only_request)" .md)" ]] || fail 'the race request is found by its printed id, not by file order'
takers=()
for n in 1 2 3 4; do mc request --take "$race" --by "taker $n" >"$sandbox/taker-$n" 2>&1 & takers+=($!); done
won=0 winner='' said=() odd=0
for n in 1 2 3 4; do
  wait "${takers[n - 1]}"; code=$?
  if ((code == 0)); then won=$((won + 1)) winner="taker $n"
  elif ! grep -q "is taken, not pending" "$sandbox/taker-$n"; then odd=1; fi
  said+=("taker $n: exit $code, $(tr '\n' ' ' <"$sandbox/taker-$n")")
done
takers_said=$(printf '\n     %s' "${said[@]}")
[[ $won == 1 ]] || fail "request --take: one of four concurrent takers wins (got $won)$takers_said"
[[ $won != 1 || $(field "$reqs/$race.md" taken_by) == "$winner" ]] ||
  fail "request --take: the file names the taker that won ($winner, file: $(field "$reqs/$race.md" taken_by))$takers_said"
((odd)) && fail "request --take: a taker that lost says the request is taken, not pending$takers_said"
rm -f "$planted"
ls -A "$reqs" | grep -q 'tmp-' && fail 'request --take leaves no temporary file'
mc request --done "$second" robots-sim:fresh >/dev/null 2>&1 && fail 'request --done takes no session'
# closed requests live as long as Claude Code keeps transcripts (cleanupPeriodDays, 30 by default), or less with
# the workspace's claude.requests-kept-days, never more; counted from the time they were closed
set_closed() { python3 - "$1" "$2" <<'PY'
import re, sys, time
path, days = sys.argv[1], int(sys.argv[2])
text = open(path).read()
state = re.search(r'^state: (\S+)$', text, re.M).group(1)
when = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(time.time() - days * 86400))
open(path, 'w').write(re.sub(rf'^{state}: .*$', f'{state}: {when}', text, count=1, flags=re.M))
PY
}
set_closed "$reqs/$id.md" 10
mc request robots-sim:fresh 'fourth' >/dev/null
[[ -e $reqs/$id.md ]] || fail 'a request closed 10 days ago is kept under the default 30 days'
set_closed "$reqs/$id.md" 40
mc request robots-sim:fresh 'fifth' >/dev/null
[[ -e $reqs/$id.md ]] && fail "a new request deletes the requests closed longer ago than Claude Code's cleanupPeriodDays"
[[ -e $reqs/$third.md ]] || fail 'a recent closed request is kept'
set_closed "$reqs/$third.md" 5
git config -f "$one/.ws/config" claude.requests-kept-days 60
mc request robots-sim:fresh 'sixth' >/dev/null
[[ -e $reqs/$third.md ]] || fail 'claude.requests-kept-days longer than cleanupPeriodDays changes nothing'
git config -f "$one/.ws/config" claude.requests-kept-days 3
mc request robots-sim:fresh 'seventh' >/dev/null
[[ -e $reqs/$third.md ]] && fail 'claude.requests-kept-days shorter than cleanupPeriodDays deletes sooner'
git config -f "$one/.ws/config" --unset claude.requests-kept-days
# a fork whose goal is done still gets its requests: it decides with the user, and declines with the reason given
mark_done() { python3 - "$one/.claude/sessions.json" "$1" "$2" <<'PY'
import json, sys
path, name, done = sys.argv[1:]
reg = json.load(open(path))
fork = next(f for f in reg['forks'].values() if f.get('name') == name)
if done:
    fork.update(status='done', done=done)
else:
    fork.pop('status', None); fork.pop('done', None)
json.dump(reg, open(path, 'w'))
PY
}
mark_done robots-sim:fresh 2026-10-16
done_id=$(mc request robots-sim:fresh 'more work' | grep -o '20[0-9]*T[0-9]*Z-[0-9a-f]*' | head -1)
[[ -e $reqs/$done_id.md ]] || fail 'request to a fork whose goal is done is written'
hook=$(echo "$event" | mc request --hook)
grep -q 'Your goal is done' <<<"$hook" || fail 'request --hook: a done fork is told to decide whether a request is its'
grep -qF -- "--decline $done_id --reason \\\"goal done (2026-10-16); ask a new fork instead, through a handoff: ws claude fork robots-sim <topic>" <<<"$hook" ||
  fail "request --hook: a done fork is given the decline that points to a new fork ($hook)"
mc request --decline "$done_id" --reason 'goal done' >/dev/null || fail 'a done fork declines a request'
mark_done robots-sim:fresh ''
mark_done robots-sim:lidar 2026-10-16
[[ -z $(echo "{\"session_id\": \"$fk\"}" | mc request --hook) ]] || fail 'request --hook: nothing for a done fork without requests'
mark_done robots-sim:lidar ''

# --- fork --prompt, --print, and fork requests from inside a session ------------------------------------------------
registry=$one/.claude/sessions.json
fork_field() { python3 -c 'import json, sys; print(next(f.get(sys.argv[3], "") for f in json.load(open(sys.argv[1]))["forks"].values() if f["name"] == sys.argv[2]))' "$registry" "$1" "$2"; }
out=$(mc fork robots-sim p1 --prompt $'Port the driver\nthen test it' </dev/null)
[[ $out == *'fake claude '*'--resume'*' -n robots-sim:p1 Port the driver'*'then test it' ]] || fail "fork --prompt: the prompt is the last argument ($out)"
[[ $(fork_field robots-sim:p1 goal) == 'Port the driver' ]] || fail 'fork --prompt: the goal is its first line'
[[ $(fork_field robots-sim:p1 prompt) == $'Port the driver\nthen test it' ]] || fail 'fork --prompt: the registry keeps the prompt'
printf '# Handoff: build the map\n' >"$one/.claude/handoffs/map.md"
map_version=$(git hash-object "$one/.claude/handoffs/map.md")
out=$(mc fork robots-sim p2 --handoff .claude/handoffs/map.md --prompt 'start with the parser' </dev/null)
grep -qx 'start with the parser' <<<"$out" && grep -q 'Read `.claude/handoffs/map.md` and follow it.$' <<<"$out" ||
  fail "fork --handoff --prompt: one message, the handoff line then the prompt ($out)"
[[ $(fork_field robots-sim:p2 goal) == 'build the map' ]] || fail 'fork --handoff --prompt: the goal is the handoff title'
echo 'from stdin' | mc fork robots-sim p3 --prompt - | grep -q 'from stdin$' || fail 'fork --prompt - reads stdin'
out=$(mc fork robots-sim p4 'do this' </dev/null 2>&1) && fail 'fork: an extra positional argument is refused'
grep -q -- '--prompt' <<<"$out" || fail "fork: the refusal names --prompt ($out)"
mc fork robots-sim p5 --model opus </dev/null | grep -q -- '--model opus' || fail 'fork: claude options still pass through'

# --- events for claude-metrics: <ws>/metrics/raw/ws/<UTC day>.jsonl, one line per event, never failing a command ----
events=$one/metrics/raw/ws/$(date -u +%F).jsonl
ev() { python3 -c 'import json, sys; [print(json.dumps(e)) for e in map(json.loads, open(sys.argv[1])) if e["event"] == sys.argv[2] and e.get("name") == sys.argv[3]]' "$events" "$@"; }
ep_lines=$(wc -l <"$home/.claude/projects/$(sed 's/[^A-Za-z0-9]/-/g' <<<"$one")/$ep.jsonl")
python3 -c 'import json, sys; e = json.loads(sys.argv[1]); sys.exit(not (e["session"] and e["entrypoint"] == "robots-sim" and e["entrypoint_session"] == sys.argv[2] and e["inherited_lines"] == int(sys.argv[3]) and e["goal"] == "Port the driver" and e["workspace"] == "robots-sim" and "handoff" not in e))' \
  "$(ev fork robots-sim:p1)" "$ep" "$ep_lines" || fail "a fork's event: its entrypoint and the lines it inherits ($(ev fork robots-sim:p1))"
[[ $(python3 -c 'import json, sys; print(json.loads(sys.argv[1])["handoff_version"])' "$(ev fork robots-sim:p2)") == "$map_version" ]] ||
  fail "a fork's event: the handoff's version is its blob hash as written, before it is marked started ($(ev fork robots-sim:p2))"
before=$(md5sum <"$registry")
out=$(mc fork robots-sim p6 --prompt 'it is "quoted"' --paths 'src/a/**' --print)
[[ $(md5sum <"$registry") == "$before" ]] || fail 'fork --print records nothing'
python3 -c 'import shlex, sys; w = shlex.split(sys.argv[1]); sys.exit(not (w[:7] == ["ws", "-C", sys.argv[2], "claude", "fork", "robots-sim", "p6"] and w[w.index("--prompt") + 1] == "it is \"quoted\"" and w[-1] == "--start"))' "$out" "$one" ||
  fail "fork --print: the command parses back to the arguments ($out)"
out=$(in_one env CLAUDE_CODE_SESSION_ID="$fk" python3 "$ws" claude fork robots-sim p7 --prompt 'map the yard' --paths 'src/yard/**' </dev/null)
[[ $(md5sum <"$registry") == "$before" ]] || fail 'fork inside a session records nothing'
[[ -z $(ev fork robots-sim:p7) ]] || fail 'fork inside a session: no fork event, nothing started'
grep -q 'fake claude' <<<"$out" && fail 'fork inside a session does not start claude'
handoff=$one/.ws/agents/handoffs/p7.md
[[ -f $handoff ]] || fail "fork inside a session writes a handoff named after the topic ($out)"
[[ $(field "$handoff" from) == robots-sim:lidar && $(field "$handoff" for) == robots-sim:p7 && $(field "$handoff" entrypoint) == robots-sim && $(field "$handoff" topic) == p7 && $(field "$handoff" goal) == 'map the yard' && $(field "$handoff" paths) == "['src/yard/**']" && $(field "$handoff" state) == pending ]] ||
  fail 'the handoff: from, for, entrypoint, topic, goal, paths, state'
grep -qx '# Handoff: map the yard' "$handoff" || fail 'the handoff has a title, its goal'
in_one env CLAUDE_CODE_SESSION_ID="$fk" python3 "$ws" claude fork robots-sim p7 --prompt 'again' >/dev/null 2>&1 </dev/null &&
  fail 'fork inside a session refuses a handoff that exists'
mc handoff --list --json | check_json 'handoff --list --json: the handoff with its command' \
  'len(d) == 1 and d[0]["name"] == "p7" and d[0]["path"] == ".ws/agents/handoffs/p7.md" and d[0]["for"] == "robots-sim:p7" and d[0]["command"].endswith("--start") and "--handoff .ws/agents/handoffs/p7.md" in d[0]["command"]'
command=$(mc handoff --list --json | python3 -c 'import json, sys; print(json.load(sys.stdin)[0]["command"])')
grep -qF "$command" <<<"$out" || fail 'fork inside a session prints the command'
mc list --json | check_json 'list --json: the open handoffs' '[h["name"] for h in d["workspaces"][0]["handoffs"]] == ["p7"]'
mc handoff --take p7 --by 'pid 7' >/dev/null && [[ $(field "$handoff" state) == taken && $(field "$handoff" taken_by) == 'pid 7' ]] || fail 'handoff --take'
mc handoff --take p7 >/dev/null 2>&1 && fail 'handoff --take of a taken handoff fails'
mc handoff --back p7 --reason 'window closed' >/dev/null && [[ $(field "$handoff" state) == pending && $(field "$handoff" reason) == 'window closed' ]] || fail 'handoff --back'
mc handoff --take .ws/agents/handoffs/p7.md >/dev/null || fail 'handoff --take by path'
out=$(in_one env CLAUDE_CODE_SESSION_ID="$fk" bash -c "${command/#ws /\"$ws\" }" </dev/null)
grep -q 'fake claude .*--resume.* -n robots-sim:p7 ' <<<"$out" || fail "the handoff's command starts the fork, even inside a session ($out)"
[[ $(field "$handoff" state) == started && -n $(field "$handoff" started) ]] || fail 'fork --handoff marks the handoff started'
mc handoff --list | grep -q p7 && fail 'a started handoff is no longer open'
in_one env CLAUDE_CODE_SESSION_ID="$fk" python3 "$ws" claude fork robots-sim p10 --handoff .claude/handoffs/map.md </dev/null >/dev/null ||
  fail 'fork inside a session with --handoff'
[[ $(field "$one/.claude/handoffs/map.md" for) == robots-sim:p10 && $(field "$one/.claude/handoffs/map.md" state) == pending ]] ||
  fail 'fork inside a session with --handoff adds the fork to that handoff'
grep -qx '# Handoff: build the map' "$one/.claude/handoffs/map.md" || fail 'the handoff given keeps its body'
printf -- '---\ngoal: survey the yard\npaths: [src/yard/**, docs/yard/**]\n---\n\n# Handoff: the yard\n' >"$one/.claude/handoffs/yard.md"
in_one env CLAUDE_CODE_SESSION_ID="$fk" python3 "$ws" claude fork robots-sim p13 --handoff .claude/handoffs/yard.md </dev/null >/dev/null ||
  fail 'fork inside a session with a handoff that has its own goal and paths'
[[ $(field "$one/.claude/handoffs/yard.md" goal) == 'survey the yard' && $(field "$one/.claude/handoffs/yard.md" paths) == "['src/yard/**', 'docs/yard/**']" ]] ||
  fail "fork --handoff without --goal or --paths keeps the handoff's own (a YAML flow list of plain globs)"
mc handoff --decline yard --reason 'reused' >/dev/null
in_one env CLAUDE_CODE_SESSION_ID="$fk" python3 "$ws" claude fork robots-sim p14 --handoff .claude/handoffs/yard.md --goal 'only the gate' --paths 'src/gate/**' </dev/null >/dev/null ||
  fail 'fork inside a session with --handoff, --goal and --paths'
[[ $(field "$one/.claude/handoffs/yard.md" goal) == 'only the gate' && $(field "$one/.claude/handoffs/yard.md" paths) == "['src/gate/**']" ]] ||
  fail "fork --handoff: --goal and --paths win over the handoff's own"
mc handoff --decline yard --reason 'checked' >/dev/null
printf -- '---\ngoal: walk the fence\npaths:\n  - src/fence/**\n  - docs/fence/**\n---\n\n# Handoff: the fence\n' >"$one/.claude/handoffs/fence.md"
[[ $(mc fork robots-sim p15 --handoff .claude/handoffs/fence.md --print) != *--paths* ]] ||
  fail "fork --handoff --print leaves the handoff's paths to the handoff, read when the command runs"
mc fork robots-sim p15 --handoff .claude/handoffs/fence.md </dev/null >/dev/null || fail 'fork --handoff from outside a session'
[[ $(fork_field robots-sim:p15 goal) == 'walk the fence' && $(fork_field robots-sim:p15 paths) == "['src/fence/**', 'docs/fence/**']" ]] ||
  fail "fork --handoff from outside a session: the handoff's goal and its block list of paths"
printf -- '---\ngoal: true\npaths: src/odd/**\n---\n\n# Handoff: the odd one\n' >"$one/.claude/handoffs/odd.md"
out=$(mc fork robots-sim p16 --handoff .claude/handoffs/odd.md 2>&1 </dev/null) || fail 'fork --handoff with odd frontmatter values'
grep -q 'its goal is not one line of text' <<<"$out" && grep -q 'its paths are not a list of globs' <<<"$out" ||
  fail "fork --handoff warns about odd frontmatter values ($out)"
[[ $(fork_field robots-sim:p16 goal) == 'the odd one' && -z $(fork_field robots-sim:p16 paths) ]] ||
  fail "fork --handoff: odd values give way to the title and the entrypoint's bounds"
mc handoff --decline map --reason 'not now' >/dev/null && [[ $(field "$one/.claude/handoffs/map.md" state) == declined && -n $(field "$one/.claude/handoffs/map.md" declined) ]] ||
  fail 'handoff --decline: its time'
mc handoff --take map >/dev/null 2>&1 && fail 'handoff --take of a declined handoff fails'
in_one env CLAUDE_CODE_SESSION_ID="$fk" python3 "$ws" claude fork robots-sim p8 --start </dev/null | grep -q 'fake claude' ||
  fail 'fork --start starts claude inside a session'
in_one env CLAUDE_CODE_SESSION_ID="$fk" WS_SETUP=1 python3 "$ws" claude fork robots-sim p9 </dev/null | grep -q 'fake claude' ||
  fail 'fork during a setup starts claude as before'
in_one env CLAUDE_CODE_SESSION_ID="$fk" python3 "$ws" claude fork robots-sim lidar --prompt x >/dev/null 2>&1 </dev/null &&
  fail 'fork inside a session still refuses a name taken'
out=$(in_one env CLAUDE_CODE_SESSION_ID="$fk" python3 "$ws" claude fork robots-sim p11 --goal 'a goal only' 2>&1 </dev/null) &&
  fail 'fork inside a session with neither --prompt nor --handoff is refused'
grep -q -- '--prompt - reads stdin' <<<"$out" || fail "fork without a brief says how to give one (got $out)"
[[ -e $one/.ws/agents/handoffs/p11.md ]] && fail 'fork without a brief writes no handoff'
printf 'the whole brief\nin two lines\n' | in_one env CLAUDE_CODE_SESSION_ID="$fk" python3 "$ws" claude fork robots-sim p12 --prompt - >/dev/null ||
  fail 'fork --prompt - inside a session'
grep -q '^in two lines$' "$one/.ws/agents/handoffs/p12.md" || fail 'fork --prompt - writes the whole brief as the handoff body'
echo "$event" | mc peers --hook | grep -q 'never fill the handoff in afterwards' ||
  fail 'the SessionStart notice says to give a fork its whole brief at once'

# --- rm of a fork never started: the registry entry goes, nothing else ------------------------------------------------
has_fork() { python3 -c 'import json, sys; sys.exit(sys.argv[2] not in json.load(open(sys.argv[1]))["forks"])' "$registry" "$1"; }
mc rm robots-sim:fresh </dev/null >/dev/null 2>&1 && fail 'rm of a fork never started asks first (no terminal: aborted)'
has_fork "$unstarted" || fail 'rm aborted keeps the entry'
out=$(mc rm robots-sim:fresh -y 2>&1) || fail "rm of a fork never started drops its entry instead of refusing ($out)"
grep -q 'never started' <<<"$out" || fail "rm says the fork never started ($out)"
has_fork "$unstarted" && fail 'rm dropped the registry entry of the fork never started'
mc list --json | check_json 'list --json: the dropped fork is gone' \
  '"'"$unstarted"'" not in {s["id"] for e in d["workspaces"][0]["entrypoints"] for s in e["forks"]}'
p1=$(python3 -c 'import json, sys; print(next(i for i, f in json.load(open(sys.argv[1]))["forks"].items() if f["name"] == "robots-sim:p1"))' "$registry")
mc rm "${p1:0:8}" -y >/dev/null 2>&1 || fail 'rm of a fork never started by id prefix'
has_fork "$p1" && fail 'rm by id prefix dropped the entry'
out=$(mc rm robots-sim:lidar -y 2>&1) && fail 'rm still refuses a running session'
grep -q running <<<"$out" || fail "rm of a running fork says it runs ($out)"
has_fork "$fk" || fail 'rm of a running fork keeps its entry'
mc rm robots-sim:nothing -y >/dev/null 2>&1 && fail 'rm of an unknown name fails'
[[ -n $(ev rm robots-sim:fresh) ]] || fail 'rm of a fork never started is an event'

# --- the other events, and a metrics folder that cannot be written --------------------------------------------------
mc scope robots-sim:lidar --goal 'map the bus' >/dev/null || fail 'scope --goal'
mc scope robots-sim:lidar --paths 'extra/**' >/dev/null && mc scope robots-sim:lidar --drop-paths 'extra/**' >/dev/null ||
  fail 'scope --paths, --drop-paths'
[[ $(ev scope robots-sim:lidar | grep -c 'extra/') == 1 && $(ev scope robots-sim:lidar | wc -l) -ge 3 ]] ||
  fail "scope --drop-paths is an event too ($(ev scope robots-sim:lidar | wc -l) scope events)"
[[ $(python3 -c 'import json, sys; print(json.loads(sys.argv[1])["goal"])' "$(ev scope robots-sim:lidar | head -n 1)") == 'map the bus' ]] ||
  fail "scope is an event with the new goal ($(ev scope robots-sim:lidar | head -n 1))"
mc rename robots-sim:p2 robots-sim:p2b >/dev/null || fail 'rename'
[[ $(python3 -c 'import json, sys; print(json.loads(sys.argv[1])["old_name"])' "$(ev rename robots-sim:p2b)") == robots-sim:p2 ]] ||
  fail "rename is an event with the old name ($(ev rename robots-sim:p2b))"
mc resume robots-sim:lidar </dev/null >/dev/null || fail 'resume'
[[ -n $(ev resume robots-sim:lidar) ]] || fail 'resume is an event'
mc scope robots-sim:lidar --done >/dev/null || fail 'scope --done'
[[ -n $(ev done robots-sim:lidar) ]] || fail 'scope --done is an event'
mc fork robots-sim pz --prompt 'quit at once' </dev/null >/dev/null && mc fork robots-sim pz --prompt 'again' </dev/null >/dev/null ||
  fail 'fork again of a fork never started'
[[ $(ev fork robots-sim:pz | wc -l) == 2 && $(ev rm robots-sim:pz | grep -c '"started": false') == 1 ]] ||
  fail "a fork never started that fork replaces is an rm event ($(ev rm robots-sim:pz))"
rm -rf "$one/metrics/raw/ws" && touch "$one/metrics/raw/ws"
out=$(mc fork robots-sim p10 --prompt 'still starts' </dev/null 2>&1) && grep -q 'fake claude' <<<"$out" ||
  fail "a metrics folder that cannot be written never fails the command ($out)"

# --- what a session records with mdtrack is signed with its name, again after a rename only -------------------------
envf=$home/claude-env
p2b=$(python3 -c 'import json, sys; print(next(k for k, f in json.load(open(sys.argv[1]))["forks"].items() if f["name"] == "robots-sim:p2b"))' "$registry")
start="{\"session_id\": \"$p2b\", \"hook_event_name\": \"SessionStart\"}"
echo "$start" | in_one env CLAUDE_ENV_FILE="$envf" python3 "$ws" claude peers --hook >/dev/null
echo "$start" | in_one env CLAUDE_ENV_FILE="$envf" python3 "$ws" claude peers --hook >/dev/null
[[ $(cat "$envf") == "export WS_SESSION_NAME=robots-sim:p2b" ]] ||
  fail "the start hook gives the session's name to its shell commands, once ($(cat "$envf"))"
out=$(mc rename robots-sim:p2b robots-sim:p2c 2>&1) || fail "rename for the author ($out)"
echo "$start" | in_one env CLAUDE_ENV_FILE="$envf" python3 "$ws" claude peers --hook >/dev/null
[[ $(tail -n 1 "$envf") == "export WS_SESSION_NAME=robots-sim:p2c" ]] ||
  fail "a renamed session signs with its new name ($(cat "$envf"))"
echo "$start" | mc peers --hook >/dev/null || fail 'the hook without CLAUDE_ENV_FILE'
printf 'export FOO=bar' >"$envf"
echo "$start" | in_one env CLAUDE_ENV_FILE="$envf" python3 "$ws" claude peers --hook >/dev/null
[[ $(head -n 1 "$envf") == 'export FOO=bar' && $(tail -n 1 "$envf") == 'export WS_SESSION_NAME=robots-sim:p2c' ]] ||
  fail "another hook's last line without a newline keeps its own line ($(cat "$envf"))"
nameless=00000000-0000-4000-8000-0000000000aa
python3 -c 'import json, sys; r = json.load(open(sys.argv[1])); r["forks"][sys.argv[2]] = {"name": None, "entrypoint": "robots-sim"}; json.dump(r, open(sys.argv[1], "w"))' "$registry" "$nameless"
rm -f "$envf"
echo "{\"session_id\": \"$nameless\", \"hook_event_name\": \"SessionStart\"}" | in_one env CLAUDE_ENV_FILE="$envf" python3 "$ws" claude peers --hook >/dev/null
[[ ! -s $envf ]] || fail "a fork without a name exports no name ($(cat "$envf"))"

# --- the registry's lock: on sessions.json itself, taken by every change, left alone by a hook with nothing to take -
lock_holder() { python3 -c 'import fcntl, sys, time; f = open(sys.argv[1]); fcntl.flock(f, fcntl.LOCK_EX); print("held", flush=True); time.sleep(float(sys.argv[2]))' "$registry" "$1"; }
exec {held}< <(lock_holder 1.5)
read -r -u "$held" _
in_one env CLAUDE_CODE_SESSION_ID="$p2b" python3 "$ws" claude scope --goal 'goal set under the lock' >/dev/null & scoping=$!
sleep 0.5
kill -0 "$scoping" 2>/dev/null || fail 'scope waits for the registry lock'
wait "$scoping" || fail 'scope once the lock is free'
exec {held}<&-
[[ $(fork_field robots-sim:p2c goal) == 'goal set under the lock' ]] || fail 'scope saves once it holds the lock'
exec {held}< <(lock_holder 3)
read -r -u "$held" _
out=$(echo "$start" | in_one timeout 1 python3 "$ws" claude peers --hook) || fail 'a hook with no rename to take leaves the lock alone'
exec {held}<&-
ls -A "$one/.claude" | grep -q 'lock' && fail "the lock adds no file to the workspace ($(ls -A "$one/.claude"))"
printf '{"pid": %s, "sessionId": "%s", "name": "robots-sim:p2d", "nameSource": "user"}' $$ "$p2b" >"$home/.claude/sessions/p2b.json"
chmod a-w "$one/.claude" "$registry"
out=$(echo "$start" | in_one python3 "$ws" claude peers --hook 2>&1) && grep -q 'additionalContext' <<<"$out" ||
  fail "a hook in a workspace whose .claude cannot be written still speaks, a /rename pending ($out)"
chmod u+w "$one/.claude" "$registry"
rm "$home/.claude/sessions/p2b.json"
[[ $(fork_field robots-sim:p2c goal) == 'goal set under the lock' ]] || fail 'a rename that cannot be saved changes nothing'

# --- prune: every session it removes is an rm event -------------------------------------------------------------------
rm -f "$one/metrics/raw/ws"
mc fork robots-sim pq --prompt 'never started' </dev/null >/dev/null
mc prune -y >/dev/null 2>&1 || fail 'prune'
[[ $(ev rm robots-sim:pq | grep -c '"started": false') == 1 ]] || fail "prune: a fork never started is an rm event ($(ev rm robots-sim:pq))"

# --- the ws inbox: requests pushed into a running session ------------------------------------------------------------
out=$(mc fork robots-sim inbox1 --prompt 'go' </dev/null)
cfg=$(grep -o -- '--mcp-config [^ ]*' <<<"$out" | cut -d' ' -f2)
sid=$(grep -o -- '--session-id [^ ]*' <<<"$out" | cut -d' ' -f2)
[[ $out == "fake claude [MCP_PROTOCOL_NEGOTIATION=legacy] --mcp-config $cfg --dangerously-load-development-channels server:ws-inbox --resume "* ]] ||
  fail "fork: the inbox's options first, the legacy MCP handshake ($out)"
python3 - "$cfg" "$sid" "$one" "$WS_TOOL" <<'PY' || fail "fork: the inbox's MCP server, given inline ($cfg)"
import json, os, sys
server = json.loads(sys.argv[1])['mcpServers']['ws-inbox']
sys.exit(not (os.path.realpath(server['command']) == os.path.realpath(sys.argv[4] + '/bin/ws')
              and server['args'] == ['-C', sys.argv[3], 'claude', 'inbox', sys.argv[2]]))
PY
mc resume robots-sim:lidar </dev/null | grep -q -- '--dangerously-load-development-channels server:ws-inbox --resume ' ||
  fail 'resume starts the session with its inbox'
mc list --json | check_json 'list --json: channel on by default' 'd["workspaces"][0]["channel"] is True'
git config -f "$one/.ws/config" claude.channel false
mc fork robots-sim inbox2 </dev/null | grep -q -- '--mcp-config' && fail 'claude.channel false: no inbox'
mc list --json | check_json 'list --json: channel false' 'd["workspaces"][0]["channel"] is False'
git config -f "$one/.ws/config" --unset claude.channel
# the inbox, run by a stand-in for Claude Code (a subshell, so the inbox is its child) over a pipe kept open
inbox=$one/.ws/agents/requests/robots-sim--inbox1
before=$(mc request robots-sim:inbox1 'left before' | rid)
elsewhere=$(mc request robots-sim:inbox1 'taken elsewhere' | rid)
mc request --take "$elsewhere" --by 'another inbox' >/dev/null || fail 'request --take for the inbox test'
again=$(mc request robots-sim:inbox1 'put back' | rid)
mc request --take "$again" --by "$sid" >/dev/null || fail 'request --take for the inbox test'
fifo=$sandbox/inbox.in pushed=$sandbox/inbox.out errors=$sandbox/inbox.err
mkfifo "$fifo"
( in_one env WS_INBOX_POLL=0.1 python3 "$ws" claude inbox "$sid" <"$fifo" >"$pushed" 2>"$errors"; : ) &
holder=$!
exec 7>"$fifo"
echo "{\"pid\": $holder, \"sessionId\": \"$sid\", \"cwd\": \"$one\", \"status\": \"idle\"}" >"$home/.claude/sessions/$holder.json"
say() { printf '%s\n' "$@" >&7; }
within() {  # within <seconds> <command...>: polls the command until it succeeds, false at the deadline
  local deadline=$((SECONDS + $1)); shift
  until "$@"; do ((SECONDS < deadline)) || return 1; sleep 0.1; done
}
answered() { grep -q "\"id\": $1," "$pushed"; }
pushed_text() { grep -q "notifications/claude/channel.*$1" "$pushed"; }
say '{"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}}' \
    '{"jsonrpc": "2.0", "method": "notifications/initialized"}'
within 10 answered 0 || fail 'inbox: answers initialize'
within 10 pushed_text 'left before' || fail 'inbox: pushes a request left before it started'
say '[1, 2]' '3' '"text"' '{"jsonrpc": "2.0", "id": 1, "method": "ping"}' \
    '{"jsonrpc": "2.0", "id": 2, "method": "tools/list"}' '{"jsonrpc": "2.0", "id": 3, "method": "no/such"}'
within 10 answered 3 || fail "inbox: a message that is not an object is skipped, the server goes on ($(cat "$errors"))"
python3 - "$pushed" <<'PY' || fail "inbox: initialize declares a channel; ping, tools/list, an unknown method ($(cat "$pushed"))"
import json, sys
by_id = {m['id']: m for m in map(json.loads, open(sys.argv[1])) if 'id' in m}
sys.exit(not (by_id[0]['result']['capabilities']['experimental'] == {'claude/channel': {}}
              and by_id[1]['result'] == {} and by_id[2]['result'] == {'tools': []}
              and by_id[3]['error']['code'] == -32601))
PY
# a registry read while it is written fails one pass, not the inbox
cp "$registry" "$sandbox/registry.saved"
printf '{"forks": ' >"$registry"
within 10 grep -q 'a pass failed' "$errors" || fail 'inbox: a broken sessions.json fails a pass, reported on stderr'
cp "$sandbox/registry.saved" "$registry"
mc request --back "$again" >/dev/null || fail 'request --back for the inbox test'
within 10 pushed_text 'put back' || fail 'inbox: a request put back is pushed again, after a broken pass'
# a request to a running session with a live inbox: accepted, and pushed
out=$(mc request robots-sim:inbox1 'while it runs' 2>&1) || fail "request to a running session with its inbox ($out)"
grep -q 'its inbox hands it the request now' <<<"$out" || fail "request to a running session: says the inbox hands it ($out)"
within 10 pushed_text 'while it runs' || fail 'inbox: pushes a request left while it runs'
python3 - "$pushed" <<'PY' || fail "inbox: one push per request, with its text and how to close it ($(cat "$pushed"))"
import json, sys
pushes = [m['params'] for m in map(json.loads, open(sys.argv[1])) if m.get('method') == 'notifications/claude/channel']
texts = [p['content'] for p in pushes]
sys.exit(not (len(pushes) == 3 and all('ws claude request --done' in t for t in texts)
              and not any('taken elsewhere' in t for t in texts) and pushes[0]['meta']['from'] == 'the user'))
PY
for text in 'left before' 'put back' 'while it runs'; do
  file=$(grep -l "$text" "$inbox"/*.md)
  [[ $(field "$file" state) == taken && $(field "$file" taken_by) == "$sid" ]] || fail "inbox: '$text' is taken by the session"
done
[[ $(field "$inbox/$elsewhere.md" taken_by) == 'another inbox' ]] || fail 'inbox: a request taken by another is left to it'
# the start hook of the same run: the pending ones are its own, those the inbox took since the process started are not
hook=$(echo "{\"session_id\": \"$sid\", \"hook_event_name\": \"SessionStart\"}" | mc request --hook)
grep -q 'while it runs\|left before' <<<"$hook" && fail "request --hook: what the inbox pushed in this run is not shown again ($hook)"
# the take is strict: a second taker of the same request gets nothing
mc request --take "$elsewhere" >/dev/null 2>&1 && fail 'request --take of a request another took fails'
# the inbox's end: its file is gone, and a session whose command line names the inbox but runs none is refused
exec 7>&-
within 10 test ! -e "$one/.ws/agents/requests/.inboxes/$sid" || fail 'inbox: removes its file when it ends'
wait "$holder"
python3 -c 'import time; time.sleep(30)' --mcp-config x --dangerously-load-development-channels server:ws-inbox &
holder=$!
echo "{\"pid\": $holder, \"sessionId\": \"$sid\", \"cwd\": \"$one\", \"status\": \"idle\"}" >"$home/.claude/sessions/$holder.json"
mc request robots-sim:inbox1 'no inbox alive' >/dev/null 2>&1 && fail 'request to a running session whose inbox is not alive is refused'
kill "$holder" 2>/dev/null; wait "$holder" 2>/dev/null; rm -f "$home/.claude/sessions/$holder.json"

((status)) || echo '   list --json, requests (write, list, hook, close, back, times, concurrent take, prune, a done fork deciding), fork --prompt, --print, handoffs asked from a session (whole at once), rm of a fork never started, the events for claude-metrics (prune and a replaced fork included), the session name for mdtrack and mdnotes, the registry lock, and the ws inbox checked'
exit $status
