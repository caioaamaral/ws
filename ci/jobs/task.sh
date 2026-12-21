#!/usr/bin/env bash
# Tasks (`ws task`, ADR 0003) through bin/ws in a sandbox workspace: a task and its gates, subtasks proposed and
# approved, a lead and two forks started with `ws claude fork --task` (a fake claude), a fork proposing a subtask, the
# user's answer reaching the lead as a request, the JSON of `show`, `list` and `inbox list`, the start hook writing
# WS_TASK and WS_SUBTASK, a review recorded and attached to a gate item, and a task fork's brief refusing a question
# that is not --side; the review page: an item's diff as hunks, a question to the explainer (a stub claude), the asks
# kept from the task's forks, and a review comment turned from an ask reaching the lead; the reviewer's worktree at a
# range's head, its test command, removed once the review is recorded; the criteria changed by the user and refused
# to the lead, a subtask given to another fork, an item answered with changes listed with the lead until superseded;
# a subtask's PR (a fake gh) holding it and the task back until it is merged;
# task.md, the subtasks and the items made trackable by a fake mdtrack, their trailer kept through every write. Each command's cases are specs: tests/unit/test_task*.py and tests/integration/test_task_demo.py.
set -uo pipefail
ws=$WS_TOOL/bin/ws
[[ -f $ws ]] || { echo "   missing $ws"; exit 1; }
sandbox=$(mktemp -d)
trap 'rm -rf "$sandbox"' EXIT
mkdir -p "$sandbox/home/.claude" "$sandbox/w/.claude" "$sandbox/bin" "$sandbox/state"
cp "$CI_DIR/lib/fake-claude" "$sandbox/bin/claude"
# A fake mdtrack: init renames <name>.md to <name>.trailer.md and adds a trailer; commit records nothing.
cat >"$sandbox/bin/mdtrack" <<'EOF'
#!/usr/bin/env bash
[[ $1 == commit ]] && exit 0
[[ $1 == init ]] || exit 2
new=${2%.md}.trailer.md; mv "$2" "$new"; printf '\n<!-- trailer v1\n# history\n## first version\n-->\n' >>"$new"
EOF
# A fake gh: the state of every PR is the content of $sandbox/pr-state; the real one never runs here.
printf '#!/bin/sh\ncat "%s"\n' "$sandbox/pr-state" >"$sandbox/bin/gh"
chmod +x "$sandbox/bin/mdtrack" "$sandbox/bin/gh"
mkdir -p "$sandbox/w/.ws" && git config -f "$sandbox/w/.ws/config" workspace.name robots-sim
git config -f "$sandbox/w/.ws/config" claude.channel false
# Every input ws resolves a workspace from points at the sandbox; never at a real workspace.
export HOME=$sandbox/home WS_HOME=$sandbox PATH=$sandbox/bin:$PATH XDG_STATE_HOME=$sandbox/state \
  WS_TARGET=$sandbox/w WS_ACTIVE=$sandbox/w WS_ROOT=$sandbox/w
unset CLAUDE_PROJECT_DIR CLAUDE_CODE_SESSION_ID CLAUDE_ENV_FILE WS_TASK WS_SUBTASK
cd "$sandbox/w" || exit 1
echo '{"entrypoints": {"robots-sim": {"id": "e-1", "scope": "workspace"}}, "forks": {}}' >.claude/sessions.json

status=0
fail() { echo "   FAIL: $*"; status=1; }
mt() { python3 "$ws" task "$@"; }
jq_() { python3 -c 'import json,sys; d=json.load(sys.stdin); print(eval(sys.argv[1]))' "$1"; }
fork_id() { python3 -c 'import json,sys; print(next(i for i,f in json.load(open(".claude/sessions.json"))["forks"].items() if f["name"]==sys.argv[1]))' "$1"; }

# --- the task and its first gates
mt new bridge --package renderer --goal 'Bring the lidar in' --accept 'points drawn' >/dev/null || fail 'new'
[[ -f tasks/renderer/bridge/task.trailer.md ]] || fail 'new writes tasks/<package>/<name>/task.trailer.md'
mt new bridge --package renderer --goal 'again' >/dev/null 2>&1 && fail 'new refuses a task that exists'
mt inbox add bridge --type gate --gate G0 --title 'the spec' >/dev/null || fail 'inbox add G0'
out=$(mt inbox approve bridge i1 2>&1) || fail 'inbox approve G0'
grep -q 'no lead' <<<"$out" || fail "approve without a lead says so ($out)"
[[ $(mt show bridge --json | jq_ 'd["task"]["status"]') == active ]] || fail 'G0 makes the task active'

# --- the lead, the split, two forks
python3 "$ws" claude fork robots-sim lead --task bridge --lead >/dev/null || fail 'fork --lead'
lead=$(fork_id robots-sim:lead)
[[ $(mt show bridge --json | jq_ 'd["task"]["lead"]') == robots-sim:lead ]] || fail 'fork --lead sets lead in task.md'
CLAUDE_CODE_SESSION_ID=$lead mt subtask propose bridge --title 'Read it' --why device --paths 'src/driver/**' >/dev/null
CLAUDE_CODE_SESSION_ID=$lead mt subtask propose bridge --title 'Draw it' --why view --paths 'src/view/**' >/dev/null
CLAUDE_CODE_SESSION_ID=$lead mt inbox add bridge --type gate --gate G1 --title split --refs s1 s2 >/dev/null || fail 'G1'
python3 "$ws" claude fork robots-sim early --task bridge --subtask s1 >/dev/null 2>&1 && fail 'fork refuses a proposed subtask'
mt inbox approve bridge i4 | grep -q 'request' || fail 'approving G1 sends the lead a request'
ls .ws/agents/requests/robots-sim--lead/*.md >/dev/null 2>&1 || fail "the lead's request file"
out=$(python3 "$ws" claude fork robots-sim driver --task bridge --subtask s1) || fail 'fork --subtask s1'
grep -q 'WS_TASK\|fake claude' <<<"$out" || fail "fork starts claude ($out)"
python3 "$ws" claude fork robots-sim view --task bridge --subtask s2 >/dev/null || fail 'fork --subtask s2'
driver=$(fork_id robots-sim:driver)
[[ $(python3 -c 'import json; f=json.load(open(".claude/sessions.json"))["forks"]; print([v["paths"] for v in f.values() if v["name"]=="robots-sim:driver"][0])') \
  == "['src/driver/**', 'tasks/renderer/bridge/subtasks/s1.trailer.md']" ]] || fail "the subtask's paths are the fork's bounds"
trailers=$(grep -c '^<!-- trailer v1$' tasks/renderer/bridge/task.trailer.md tasks/renderer/bridge/subtasks/s1.trailer.md \
  tasks/renderer/bridge/inbox/i4.trailer.md | grep -c ':1$')
[[ $trailers == 3 ]] || fail 'task.md, a subtask and an item keep one trailer each through their writes'
[[ $(mt show bridge --json | jq_ 'd["task"]["file"]') == "$PWD/tasks/renderer/bridge/task.trailer.md" ]] ||
  fail "show gives the task's file"

# --- a fork proposes, the user approves
out=$(CLAUDE_CODE_SESSION_ID=$driver mt subtask propose bridge --title 'A point type' --why shared --json)
[[ $(jq_ 'd["parent"]' <<<"$out") == s1 ]] || fail "a fork's proposal grows from its subtask ($out)"
item=$(jq_ 'd["item"]' <<<"$out")
[[ $(mt inbox list --json | jq_ '[i["id"] for i in d["items"]]') == "['$item']" ]] || fail 'inbox list has the proposal'
mt inbox approve bridge "$item" --note 'keep it small' >/dev/null || fail 'approve the proposal'
shown=$(mt show bridge --json)
[[ $(jq_ '[(s["id"], s["status"], s["fork"]) for s in d["subtasks"]]' <<<"$shown") == \
   "[('s1', 'active', 'robots-sim:driver'), ('s2', 'active', 'robots-sim:view'), ('s3', 'active', None)]" ]] \
  || fail "show: three subtasks, the forks named ($(jq_ 'd["subtasks"]' <<<"$shown"))"
[[ $(mt list --json | jq_ 'd["tasks"][0]["next_gate"]') == G2 ]] || fail 'list: the next gate'
[[ $(python3 "$ws" claude list --json | jq_ '[f.get("subtask") for f in d["workspaces"][0]["entrypoints"][0]["forks"]]' | tr -d "'" ) \
   == *s1* ]] || fail 'claude list --json shows the subtask'

# --- a review, written by ws task review add, attached to the G3 item
mt subtask propose bridge --title 'Its tests' --why tests --paths 'src/driver/**' --test true >/dev/null || fail 'propose --test'
mt inbox add bridge --type gate --gate G3 --title integration --blocks all >/dev/null || fail 'G3'
mt review add bridge --subtask s1 --range src/driver@a..b --verdict changes --criterion a1=unmet --item i7 \
  --finding '{"severity": "high", "file": "driver.cpp", "issue": "drops the last point", "confirmed": true}' >/dev/null \
  || fail 'review add'
shown=$(mt show bridge --json)
[[ $(jq_ '[(r["id"], r["verdict"], r["criteria"][0]["met"], r["findings"][0]["confirmed"]) for r in d["reviews"]]' <<<"$shown") == \
   "[('r1', 'changes', False, True)]" ]] || fail "show: the review's fields ($(jq_ 'd["reviews"]' <<<"$shown"))"
[[ $(jq_ '[i["review"]["id"] for i in d["inbox"] if i["id"] == "i7"]' <<<"$shown") == "['r1']" ]] \
  || fail 'the review is the G3 item'"'"'s evidence'
[[ $(jq_ '[s["test"] for s in d["subtasks"] if s["id"] == "s4"]' <<<"$shown") == "['true']" ]] || fail "the subtask's test"

# --- the start hook and the brief
env_file=$sandbox/env
start=$(echo "{\"session_id\": \"$driver\", \"hook_event_name\": \"SessionStart\"}" |
  CLAUDE_ENV_FILE=$env_file python3 "$ws" claude peers --hook)
grep -q 'You work on the task' <<<"$start" || fail 'the start context'
grep -q 'No question goes in your brief' <<<"$start" && ! grep -q 'recommend <label>' <<<"$start" \
  || fail "a task fork's brief notice leaves the questions out"
grep -qx 'export WS_TASK=renderer/bridge' "$env_file" && grep -qx 'export WS_SUBTASK=s1' "$env_file" \
  || fail "the start hook writes WS_TASK and WS_SUBTASK ($(cat "$env_file" 2>/dev/null))"
# The user is asked only through the task's inbox: no brief question from a task fork, --side included.
for side in '' --side; do
  out=$(CLAUDE_CODE_SESSION_ID=$driver python3 "$ws" claude brief ask 'Which type?' $side 2>&1) \
    && fail "a worker asks no brief question ($side)"
  grep -q 'send the question to the lead (SendMessage to robots-sim:lead)' <<<"$out" \
    || fail "the worker's refusal names the lead ($out)"
  out=$(CLAUDE_CODE_SESSION_ID=$lead python3 "$ws" claude brief ask 'Which type?' $side 2>&1) \
    && fail "the lead asks no brief question ($side)"
  grep -q 'ws task inbox add renderer/bridge --type <gate|contract|decision-batch|criterion|approval>' <<<"$out" \
    || fail "the lead's refusal names the inbox command ($out)"
done

# --- the review page: a diff, an ask to the explainer (a stub: the real claude never runs here), a comment from it
repo=src/driver
mkdir -p "$repo" && git -C "$repo" init -q && printf 'a\nb\n' >"$repo/points.py"
g() { git -C "$repo" -c user.email=ci@example.org -c user.name=ci "$@"; }
g add -A && g commit -qm one && printf 'a\nB\n' >"$repo/points.py" && g commit -qam two
mt inbox add bridge --type contract --title 'the reader' --blocks s1 --range "$repo@HEAD~1..HEAD" >/dev/null \
  || fail 'inbox add --range'
[[ $(mt inbox diff bridge i8 --json | jq_ '[(l["sign"], l["old"], l["new"]) for l in d["files"][0]["hunks"][0]["lines"]]') \
   == "[(' ', 1, 1), ('-', 2, None), ('+', None, 2)]" ]] || fail 'inbox diff: the hunk and its numbers'
cat >"$sandbox/bin/stub-claude" <<'EOF'
#!/bin/sh
cat >"$STUB_PROMPT"
echo "$*" >"$STUB_ARGS"
echo 'Line 2 upper-cases b (points.py:2).'
EOF
chmod +x "$sandbox/bin/stub-claude"
export WS_EXPLAINER_CLAUDE=$sandbox/bin/stub-claude STUB_PROMPT=$sandbox/prompt STUB_ARGS=$sandbox/args
ask=$(mt ask bridge i8 --line points.py:2 'Why upper case?' --json) || fail "ask ($ask)"
[[ $(jq_ '(d["id"], d["status"], d["line"], d["side"])' <<<"$ask") == "('a1', 'answered', 2, 'new')" ]] \
  || fail "ask: the answer kept ($ask)"
grep -q -- '--agent ws:explainer --tools Read,Grep,Glob' "$STUB_ARGS" || fail "ask runs the explainer ($(cat "$STUB_ARGS"))"
grep -q '^+B' "$STUB_PROMPT" && grep -q 'Bring the lidar in' "$STUB_PROMPT" || fail 'ask: the hunk and task.md in the prompt'
[[ $(mt asks bridge --json | jq_ '[a["id"] for a in d["asks"]]') == "['a1']" ]] || fail 'asks --json'
WS_TASK=renderer/bridge mt asks bridge >/dev/null 2>&1 && fail 'a fork on the task cannot read the asks'
[[ $(WS_TASK=renderer/bridge mt show bridge --json | jq_ '[i["asks"] for i in d["inbox"] if i["id"] == "i8"]') == "[[]]" ]] \
  || fail 'show gives a fork its items without asks'
mt inbox changes bridge i8 --comment 'points.py:2=Keep it lower.' --from-ask 1=a1 >/dev/null || fail 'changes --comment'
request=$(cat .ws/agents/requests/robots-sim--lead/*.md)
grep -q 'points.py:2: Keep it lower. (the user asked: "Why upper case?")' <<<"$request" \
  && ! grep -q 'upper-cases' <<<"$request" || fail "the request quotes the question, never the answer"

# --- the criteria, a subtask given to another fork, an item superseded
[[ $(mt criterion add bridge 'points carry their time' --json | jq_ 'd["criterion"]["id"]') == a2 ]] || fail 'criterion add'
mt criterion drop bridge a2 >/dev/null || fail 'criterion drop'
[[ $(mt criterion add bridge 'one more' --json | jq_ 'd["criterion"]["id"]') == a3 ]] || fail 'an id is never given twice'
CLAUDE_CODE_SESSION_ID=$lead mt criterion set bridge a1 x >/dev/null 2>&1 && fail 'the lead does not change a criterion'
[[ $(mt show bridge --json | jq_ '[c["id"] for c in d["task"]["acceptance"]]') == "['a1', 'a3']" ]] || fail 'show: the criteria'
CLAUDE_CODE_SESSION_ID=$driver mt subtask assign bridge s4 --fork robots-sim:view >/dev/null 2>&1 && fail 'a worker does not assign'
CLAUDE_CODE_SESSION_ID=$lead mt subtask assign bridge s4 --fork robots-sim:view >/dev/null || fail 'subtask assign'
[[ $(mt show bridge --json | jq_ '[s["fork"] for s in d["subtasks"] if s["id"] == "s4"]') == "['robots-sim:view']" ]] \
  || fail 'assign sets the fork'
ls .ws/agents/requests/robots-sim--view/*.md >/dev/null 2>&1 || fail 'the assigned fork is told'
mt inbox list | grep -q '^renderer/bridge i8  changes .*(with the lead)$' || fail "inbox list: i8 with the lead ($(mt inbox list))"
new=$(mt inbox add bridge --type contract --title 'the reader, lower' --blocks s1 --supersedes i8 --json | jq_ 'd["id"]')
[[ $(mt inbox list --json | jq_ '[i["id"] for i in d["items"] if i["with_lead"]]') == '[]' ]] || fail 'superseded: not listed'
[[ $(mt show bridge --json | jq_ '[i["superseded_by"] for i in d["inbox"] if i["id"] == "i8"]') == "['$new']" ]] \
  || fail 'the old item names the new'

# --- the reviewer's worktree at the head, whatever the checkout holds
head=$(git -C "$repo" rev-parse HEAD)
echo '{}' >"$repo/package.json" && g add package.json && g commit -qm node
node_head=$(git -C "$repo" rev-parse HEAD)
git -C "$repo" checkout -q HEAD~2
made=$(mt review prepare bridge s1 --range "$repo@HEAD~1..$node_head" --json) || fail "review prepare ($made)"
wt=$(jq_ 'd["path"]' <<<"$made")
[[ $wt == "$sandbox/w/scratchpads/renderer/wt-review-bridge-s1-${node_head:0:8}" && -f $wt/package.json ]] \
  || fail "review prepare: a worktree at the head ($made)"
[[ $(jq_ '(d["test"], d["source"])' <<<"$made") == "(None, 'none')" ]] \
  || fail "review prepare: no test of its own kind for a package.json ($made)"
if bwrap --ro-bind / / -- true 2>/dev/null; then   # the review run's sandbox, where bwrap can make one
  (cd "$wt" && mt review run "touch built $sandbox/w/outside") >/dev/null 2>&1
  [[ -e $wt/built && ! -e $sandbox/w/outside ]] || fail 'review run writes in the worktree only'
  (cd "$sandbox/w" && mt review run true) 2>/dev/null && fail 'review run outside a review worktree'
fi
mt subtask test bridge s1 'make check' >/dev/null || fail 'subtask test'
[[ $(mt review prepare bridge s1 --range "$repo@HEAD~1..$node_head" --json | jq_ 'd["run"]') == \
   "cd $wt && ws task review run --worktree $wt 'make check'" ]] || fail "review prepare: the subtask's test, sandboxed"
[[ $(mt review prepare bridge s1 --range "$repo@HEAD~1..$node_head" | head -1) == "$wt" ]] || fail 'review prepare: reused'
mt review prepare bridge s2 --range "$repo@HEAD..$head" >/dev/null || fail 'review prepare s2'
mt review add bridge --subtask s1 --range "$repo@HEAD~1..$node_head" --verdict pass >/dev/null || fail 'review add s1'
[[ ! -e $wt ]] || fail 'review add removes the reviewed worktree'
mt review prepare bridge --clean | grep -q 'removed 1 review worktree' || fail 'review prepare --clean'
[[ -z $(ls scratchpads/renderer) && $(git -C "$repo" worktree list | wc -l) == 1 ]] || fail 'every review worktree gone'

# --- the PRs: a subtask and the task are done only once they are merged
echo OPEN >"$sandbox/pr-state"
CLAUDE_CODE_SESSION_ID=$driver mt subtask pr bridge s1 someone/driver#12 >/dev/null || fail 'subtask pr'
CLAUDE_CODE_SESSION_ID=$driver mt subtask done bridge s1 >/dev/null 2>&1 && fail 'done is refused while the PR is open'
mt inbox approve bridge i7 >/dev/null || fail 'approve G3'
[[ $(mt show bridge --json | jq_ '(d["task"]["status"], d["task"]["prs_open"][0]["ref"])') == \
   "('merging', 'someone/driver#12')" ]] || fail "G3 with a PR open: merging ($(mt show bridge))"
mt show bridge | grep -qx '  s1  someone/driver#12' || fail 'show lists the PR still open'
echo MERGED >"$sandbox/pr-state"
mt prs bridge | grep -q '^task renderer/bridge: done$' || fail 'prs: every PR merged, the task is done'
CLAUDE_CODE_SESSION_ID=$driver mt subtask done bridge s1 >/dev/null || fail 'done once the PR is merged'

((status)) || echo '   a task, its gates, a lead and two forks, a proposal approved, a review, show/list/inbox JSON, the hook, the review page, the review worktree, the criteria, assign, supersedes, subtask test, review run, the PRs and merging'
exit $status
