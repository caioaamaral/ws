#!/usr/bin/env bash
# task-guard.py in a sandbox workspace with a task: what a worker, the lead and a session without a task may write,
# through Write, Edit, MultiEdit, NotebookEdit and Bash, that no fork on the task reads the asks (Read, Grep, Glob,
# Bash), and that none asks the user with AskUserQuestion. Prints PASS or BLOCK per call and checks it.
set -uo pipefail
hook=$(cd "$(dirname "$0")" && pwd)/task-guard.py
sandbox=$(mktemp -d)
trap 'rm -rf "$sandbox"' EXIT
w=$sandbox/w
t=$w/tasks/renderer/bridge
mkdir -p "$w/.ws" "$w/.claude" "$t/subtasks" "$t/inbox" "$t/decisions" "$t/reviews" "$t/contracts" "$w/src/a" "$w/src/b"
git config -f "$w/.ws/config" workspace.name robots-sim
cat >"$w/.claude/sessions.json" <<'EOF'
{"entrypoints": {"robots-sim": {"id": "e-1", "scope": "workspace"}},
 "forks": {"f-1": {"name": "robots-sim:s1", "paths": ["src/a/**", "tasks/renderer/bridge/subtasks/s1.md"]},
           "f-lead": {"name": "robots-sim:lead", "paths": ["**", "tasks/renderer/bridge/**"]}}}
EOF
gates='{"G0": {"status": "approved"}, "G1": {"status": "approved"}, "G2": {"status": "open"}, "G3": {"status": "pending"}}'
printf -- '---\nkind: task\nname: bridge\nlead: robots-sim:lead\ngates: %s\n---\n# bridge\n' "$gates" >"$t/task.md"
printf -- '---\nkind: subtask\nid: s1\nstatus: active\n---\n# s1\n\n## Handoff notes\n\n<!-- notes -->\n' >"$t/subtasks/s1.md"
printf -- '---\nkind: subtask\nid: s2\nstatus: active\n---\n# s2\n\n## Handoff notes\n' >"$t/subtasks/s2.md"
printf -- '---\nkind: inbox\nid: i1\nstatus: open\n---\nWhat it asks.\n' >"$t/inbox/i1.md"
printf -- '---\nid: d1\nstatus: taken\n---\n# d1\n' >"$t/decisions/d1.md"
printf 'the points type\n' >"$t/contracts/points.md"
failed=0

call() {  # call <expected> <who: worker|lead|none|worker2> <tool> <json of tool_input>
  local expected=$1 who=$2 tool=$3 input=$4 session rc got env=(WS_TASK=renderer/bridge)
  case $who in
    worker) session=f-1; env+=(WS_SUBTASK=s1) ;;
    worker2) session=f-2; env+=(WS_SUBTASK=s2) ;;
    lead) session=f-lead; env+=(WS_SUBTASK=) ;;
    none) session=f-x; env=() ;;
  esac
  jq -n --arg t "$tool" --argjson i "$input" --arg s "$session" --arg c "$w" \
    '{session_id: $s, cwd: $c, hook_event_name: "PreToolUse", tool_name: $t, tool_input: $i}' |
    env -u WS_TASK -u WS_SUBTASK CLAUDE_PROJECT_DIR="$w" WS_HOME="$sandbox" "${env[@]}" "$hook" 2>"$sandbox/err"
  rc=$?
  got=$([[ $rc == 2 ]] && echo BLOCK || echo PASS)
  [[ $got == "$expected" ]] || { echo "FAIL: expected $expected, got $got: $who $tool $input ($(cat "$sandbox/err"))"; failed=1; }
}
write() { jq -n --arg p "$1" --arg c "$2" '{file_path: $p, content: $c}'; }
edit() { jq -n --arg p "$1" --arg o "$2" --arg n "$3" '{file_path: $p, old_string: $o, new_string: $n}'; }
bash_() { jq -n --arg c "$1" '{command: $c}'; }
s1=$(cat "$t/subtasks/s1.md")

# a worker: its bounds and its own subtask's notes
call PASS worker Write "$(write "$w/src/a/x.py" 'x')"
call BLOCK worker Write "$(write "$w/src/b/x.py" 'x')"
call PASS worker Write "$(write /tmp/elsewhere.txt 'x')"
call PASS worker Edit "$(edit "$t/subtasks/s1.md" '<!-- notes -->' 'Done: the reader. Left: the tests.')"
call BLOCK worker Edit "$(edit "$t/subtasks/s1.md" 'status: active' 'status: done')"
call BLOCK worker Write "$(write "$t/subtasks/s1.md" "${s1/status: active/status: done}")"
call PASS worker Write "$(write "$t/subtasks/s1.md" "${s1/<!-- notes -->/Done.}")"
call BLOCK worker Edit "$(edit "$t/subtasks/s2.md" '## Handoff notes' '## Handoff notes x')"
call BLOCK worker Write "$(write "$t/plan.md" 'my plan')"
call BLOCK worker Edit "$(edit "$t/inbox/i1.md" 'What it asks.' 'Approve me.')"
call BLOCK worker Write "$(write "$t/task.md" 'x')"
call BLOCK worker Write "$(write "$t/reviews/r1.md" 'x')"
call BLOCK worker MultiEdit "$(jq -n --arg p "$t/subtasks/s1.md" '{file_path: $p, edits: [{old_string: "<!-- notes -->", new_string: "ok"}, {old_string: "id: s1", new_string: "id: s9"}]}')"
call BLOCK worker NotebookEdit "$(jq -n --arg p "$w/src/b/n.ipynb" '{notebook_path: $p}')"
# contracts: the worker whose bounds name them, until G2
call BLOCK worker Edit "$(edit "$t/contracts/points.md" 'points' 'point')"
# the lead: plan, decisions, inbox text; never task.md, contracts, subtasks or front matter
call PASS lead Write "$(write "$t/plan.md" '# plan')"
call PASS lead Edit "$(edit "$t/decisions/d1.md" '# d1' '# d1: 200 Hz, because the device sends at 200 Hz')"
call BLOCK lead Edit "$(edit "$t/decisions/d1.md" 'status: taken' 'status: vetoed')"
call PASS lead Edit "$(edit "$t/inbox/i1.md" 'What it asks.' 'What it asks, and what I recommend.')"
call BLOCK lead Edit "$(edit "$t/inbox/i1.md" 'status: open' 'status: approved')"
call BLOCK lead Edit "$(edit "$t/task.md" '# bridge' '# bridge v2')"
call BLOCK lead Edit "$(edit "$t/contracts/points.md" 'points' 'point')"
call BLOCK lead Edit "$(edit "$t/subtasks/s1.md" '<!-- notes -->' 'x')"
call PASS lead Write "$(write "$w/src/b/y.py" 'y')"
# Bash into the task folder
call BLOCK worker Bash "$(bash_ "echo done >> $t/subtasks/s1.md")"
call BLOCK worker Bash "$(bash_ "sed -i s/active/done/ tasks/renderer/bridge/subtasks/s1.md")"
call BLOCK lead Bash "$(bash_ "cat new.md | tee $t/task.md")"
call BLOCK lead Bash "$(bash_ "rm $t/inbox/i1.md")"
call PASS lead Bash "$(bash_ "cat > $t/plan.md <<'EOF'
# plan
EOF")"
call PASS worker Bash "$(bash_ "ws task subtask done renderer/bridge s1 > /dev/null")"
call PASS worker Bash "$(bash_ "pytest src/a > /tmp/log 2>&1; echo x > build.log")"
call PASS worker Bash "$(bash_ "cat $t/task.md")"
# a session without a task, and a worker the registry does not know (no bounds; the task folder still guarded)
call PASS none Write "$(write "$t/task.md" 'x')"
call PASS none Bash "$(bash_ "echo x > $t/task.md")"
call PASS worker2 Write "$(write "$w/src/b/x.py" 'x')"
call BLOCK worker2 Write "$(write "$t/subtasks/s1.md" 'x')"
# subtasks given to a fork with ws task subtask assign: their notes are its to write, their front matter still not
printf -- '---\nkind: subtask\nid: s3\nfork: robots-sim:s1\nstatus: done\n---\n# s3\n\n## Handoff notes\n\n<!-- n -->\n' >"$t/subtasks/s3.md"
printf -- '---\nkind: subtask\nid: s4\nfork: "robots-sim:lead"\nstatus: active\n---\n# s4\n\n## Handoff notes\n\n<!-- n -->\n' >"$t/subtasks/s4.md"
printf -- '---\nkind: subtask\nid: s5\nfork: robots-sim:other\nstatus: active\n---\n# s5\n\n## Handoff notes\n\n<!-- n -->\n' >"$t/subtasks/s5.md"
call PASS worker Edit "$(edit "$t/subtasks/s3.md" '<!-- n -->' 'Done by robots-sim:s1 along with s1.')"
call BLOCK worker Edit "$(edit "$t/subtasks/s3.md" 'status: done' 'status: active')"
call BLOCK worker Bash "$(bash_ "echo done >> $t/subtasks/s3.md")"
call BLOCK worker Edit "$(edit "$t/subtasks/s5.md" '<!-- n -->' 'x')"
call BLOCK worker Edit "$(edit "$t/subtasks/s4.md" '<!-- n -->' 'x')"
call PASS lead Edit "$(edit "$t/subtasks/s4.md" '<!-- n -->' 'The lead did it.')"
call BLOCK lead Edit "$(edit "$t/subtasks/s3.md" '<!-- n -->' 'x')"
call BLOCK worker2 Edit "$(edit "$t/subtasks/s3.md" '<!-- n -->' 'x')"
# G2 approved: the contract is frozen; a worker whose bounds name it could write it before
python3 - "$w/.claude/sessions.json" <<'EOF'
import json, sys
d = json.load(open(sys.argv[1])); d['forks']['f-1']['paths'].append('tasks/renderer/bridge/contracts/**')
json.dump(d, open(sys.argv[1], 'w'))
EOF
call PASS worker Edit "$(edit "$t/contracts/points.md" 'points' 'point')"
sed -i 's/"G2": {"status": "open"}/"G2": {"status": "approved"}/' "$t/task.md"
call BLOCK worker Edit "$(edit "$t/contracts/points.md" 'points' 'point')"
grep -q 'ws task inbox add renderer/bridge --type contract' "$sandbox/err" || { echo 'FAIL: the refusal names the command'; failed=1; }

# the asks of the review page: no fork on the task reads or writes them
mkdir -p "$t/inbox/i1/asks"
printf -- '---\nkind: ask\nid: a1\n---\n## Answer\n' >"$t/inbox/i1/asks/a1.md"
read_() { jq -n --arg p "$1" '{file_path: $p}'; }
search() { jq -n --arg p "$1" --arg g "$2" '{pattern: "x", path: $p, glob: $g}'; }
for who in worker lead; do
  call BLOCK $who Read "$(read_ "$t/inbox/i1/asks/a1.md")"
  call BLOCK $who Grep "$(search "$t/inbox/i1/asks" '')"
  call BLOCK $who Grep "$(search "$t/inbox/i1" '')"
  call BLOCK $who Grep "$(search "$t" '**/asks/*.md')"
  call BLOCK $who Glob "$(jq -n '{pattern: "tasks/*/*/inbox/*/asks/*"}')"
  call BLOCK $who Glob "$(jq -n --arg p "$t/inbox" '{pattern: "*/asks/*.md", path: $p}')"
  call BLOCK $who Bash "$(bash_ "cat $t/inbox/i1/asks/a1.md")"
  call BLOCK $who Bash "$(bash_ "grep -r frame tasks/renderer/bridge/inbox/i1/asks")"
  call BLOCK $who Bash "$(bash_ 'ws task asks renderer/bridge --json')"
  call BLOCK $who Bash "$(bash_ "ws -C $w task ask renderer/bridge i1 'why?'")"
  call PASS $who Read "$(read_ "$t/inbox/i1.md")"
  call PASS $who Grep "$(search "$w/src" '*.py')"
  call PASS $who Glob "$(jq -n --arg p "$w/src" '{pattern: "**/*.py", path: $p}')"
  call PASS $who Bash "$(bash_ 'ws task show renderer/bridge --json')"
  call PASS $who Bash "$(bash_ 'grep -rn tasks src/a/asks.py')"
done
call BLOCK lead Write "$(write "$t/inbox/i1/asks/a2.md" 'x')"
call BLOCK lead Edit "$(edit "$t/inbox/i1/asks/a1.md" '## Answer' '## Answer x')"
grep -q "the user's asks" "$sandbox/err" || { echo 'FAIL: the refusal says why'; failed=1; }
call PASS none Read "$(read_ "$t/inbox/i1/asks/a1.md")"
call PASS none Bash "$(bash_ 'ws task asks renderer/bridge')"

# AskUserQuestion: the user is asked only through the task's inbox; the refusal names the command for the role
question=$(jq -n '{questions: [{question: "Which type?", header: "Type", multiSelect: false,
  options: [{label: "float", description: "x"}, {label: "double", description: "y"}]}]}')
call BLOCK lead AskUserQuestion "$question"
grep -q 'ws task inbox add renderer/bridge --type <gate|contract|decision-batch|criterion|approval>' "$sandbox/err" \
  || { echo "FAIL: the lead's refusal names the inbox command ($(cat "$sandbox/err"))"; failed=1; }
call BLOCK worker AskUserQuestion "$question"
grep -q 'a worker never asks the user: send the question to the lead (SendMessage to robots-sim:lead)' "$sandbox/err" \
  || { echo "FAIL: the worker's refusal names the lead ($(cat "$sandbox/err"))"; failed=1; }
call BLOCK worker2 AskUserQuestion "$question"
call PASS none AskUserQuestion "$question"

# trackable files (<name>.trailer.md): the same rules, and G2 read from task's trackable file
trailer=$'\n<!-- trailer v1\n# history\nabc\n-->\n'
for f in task subtasks/s1 subtasks/s2; do
  { cat "$t/$f.md"; printf '%s' "$trailer"; } >"$t/$f.trailer.md" && rm "$t/$f.md"
done
call PASS worker Edit "$(edit "$t/subtasks/s1.trailer.md" '## Handoff notes' '## Handoff notes and more')"
call BLOCK worker Edit "$(edit "$t/subtasks/s1.trailer.md" 'status: active' 'status: done')"
call BLOCK worker Edit "$(edit "$t/subtasks/s2.trailer.md" '## Handoff notes' '## Handoff notes x')"
call BLOCK worker Write "$(write "$t/task.trailer.md" 'x')"
call BLOCK lead Edit "$(edit "$t/task.trailer.md" '# bridge' '# bridge v2')"
call BLOCK worker Edit "$(edit "$t/contracts/points.md" 'points' 'point')"
sed -i 's/"G2": {"status": "approved"}/"G2": {"status": "open"}/' "$t/task.trailer.md"
call PASS worker Edit "$(edit "$t/contracts/points.md" 'points' 'point')"
# a subtask given with ws task subtask assign, trackable: its notes still the fork's, its front matter not
{ cat "$t/subtasks/s3.md"; printf '%s' "$trailer"; } >"$t/subtasks/s3.trailer.md" && rm "$t/subtasks/s3.md"
call PASS worker Edit "$(edit "$t/subtasks/s3.trailer.md" '<!-- n -->' 'Done by robots-sim:s1 along with s1.')"
call BLOCK worker Edit "$(edit "$t/subtasks/s3.trailer.md" 'status: done' 'status: active')"
call BLOCK worker2 Edit "$(edit "$t/subtasks/s3.trailer.md" '<!-- n -->' 'x')"

[[ $failed == 0 ]] && echo 'task-guard.py: all cases pass'
exit $failed
