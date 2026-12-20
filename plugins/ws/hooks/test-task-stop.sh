#!/usr/bin/env bash
# task-stop.py in a sandbox workspace: a worker stops only with its handoff notes written and its tests passing; a
# passing run is not repeated while the repository does not change; the escape after three blocks; the ci triggers
# when the subtask has no test command; the lead, a parked subtask and a session without a task stop freely; a trackable subtask file is read the same;
# a task fork, the lead included, whose last reply ends on a question is blocked once, told where the question goes.
set -uo pipefail
hook=$(cd "$(dirname "$0")" && pwd)/task-stop.py
sandbox=$(mktemp -d)
trap 'rm -rf "$sandbox"' EXIT
w=$sandbox/w
t=$w/tasks/renderer/bridge
mkdir -p "$w/.ws" "$w/ci" "$t/subtasks" "$w/src/a" "$sandbox/bin" "$sandbox/state"
git config -f "$w/.ws/config" workspace.name robots-sim
git -C "$w/src/a" init -q && git -C "$w/src/a" -c user.name=t -c user.email=t@t commit -q --allow-empty -m start
runs=$sandbox/runs
subtask() {  # subtask <notes> [<test field line>] [<status>]
  printf -- '---\nkind: subtask\nid: s1\npaths: ["src/a/**"]\n%sstatus: %s\n---\n# s1\n\n## Handoff notes\n\n%s\n' \
    "${2:+$2$'\n'}" "${3:-active}" "$1" >"$t/subtasks/s1.md"
}
failed=0
stop() {  # stop <expected: block|pass|escape> [VAR=value...]: one Stop event of the session f-1
  local expected=$1 out got
  shift
  out=$(echo '{"session_id": "f-1", "hook_event_name": "Stop", "stop_hook_active": false}' |
    env -i PATH="$sandbox/bin:/usr/bin:/bin" HOME="$sandbox" XDG_STATE_HOME="$sandbox/state" CLAUDE_PROJECT_DIR="$w" \
      WS_HOME="$sandbox" WS_TASK=renderer/bridge WS_SUBTASK=s1 "$@" "$hook")
  if [[ $out == *'"decision": "block"'* ]]; then got=block
  elif [[ $out == *systemMessage* ]]; then got=escape
  elif [[ -z $out ]]; then got=pass
  else got="other: $out"; fi
  [[ $got == "$expected" ]] || { echo "FAIL ($LINENO): expected $expected, got $got: $out"; failed=1; }
  last=$out
}
test_line="test: \"echo run >> $runs; test -f src/a/ok\""

subtask '<!-- what is done -->' "$test_line"
stop block
[[ $last == *'Handoff notes'* && $last == *'tests of your bounds fail'* ]] || { echo "FAIL: names both ($last)"; failed=1; }
subtask 'Done: the reader.' "$test_line"
stop block
[[ $last != *'Handoff notes'* && $last == *'test -f src/a/ok'* ]] || { echo "FAIL: names the test only ($last)"; failed=1; }
stop block
stop escape                                    # three blocks in a row: the fourth stop goes through: the stop goes through, the user told
stop block                                     # and the count starts again
touch "$w/src/a/ok"
stop pass
before=$(wc -l <"$runs")
stop pass                                      # nothing changed: the passing run is not repeated
[[ $(wc -l <"$runs") == "$before" ]] || { echo 'FAIL: a passing run was repeated'; failed=1; }
echo more >"$w/src/a/new.txt"
stop pass                                      # a change: run again
[[ $(wc -l <"$runs") -gt $before ]] || { echo 'FAIL: a change did not rerun the tests'; failed=1; }
stop pass WS_TASK_STOP=off
subtask '' "$test_line"
stop pass WS_TASK_STOP=off

# no test field: the jobs the workspace's triggers name for the paths, through ws ci
printf '#!/bin/sh\necho "$*" >>%s\n[ -f %s ]\n' "$sandbox/ws-calls" "$sandbox/ci-ok" >"$sandbox/bin/ws"
chmod +x "$sandbox/bin/ws"
printf '# triggers\nsrc/a/*    alpha beta\nsrc/b/*    gamma\n~ws/lib/*  unit\n' >"$w/ci/triggers"
subtask 'Done.'
stop block
grep -q -- "-C $w ci alpha beta" "$sandbox/ws-calls" || { echo "FAIL: ws ci alpha beta ($(cat "$sandbox/ws-calls"))"; failed=1; }
touch "$sandbox/ci-ok"
stop pass
rm "$w/ci/triggers"
subtask 'Done.'
stop pass                                      # no test field, no triggers: the notes alone

# who is not checked
subtask '' "$test_line" parked
stop pass
subtask '' "$test_line"
stop pass WS_SUBTASK=
out=$(echo '{"session_id": "x"}' | env -i PATH=/usr/bin:/bin CLAUDE_PROJECT_DIR="$w" "$hook")
[[ -z $out ]] || { echo "FAIL: a session without a task ($out)"; failed=1; }
[[ $(echo 'not json' | "$hook"; echo $?) == 0 ]] || { echo 'FAIL: bad input exits 0'; failed=1; }

# a trackable subtask file (subtask propose makes s<N>.trailer.md through mdtrack): read the same, its trailer left out
trailer=$'\n<!-- trailer v1\n# history\n## first version\n# notes\n## n1\ntext: some words\n-->\n'
subtask '<!-- what is done -->' "$test_line"
{ cat "$t/subtasks/s1.md"; printf '%s' "$trailer"; } >"$t/subtasks/s1.trailer.md" && rm "$t/subtasks/s1.md"
stop block
[[ $last == *'Handoff notes'* && $last == *'s1.trailer.md'* ]] || { echo "FAIL: trackable, names its notes ($last)"; failed=1; }
rm "$t/subtasks/s1.trailer.md"
subtask 'Done: the reader.'
{ cat "$t/subtasks/s1.md"; printf '%s' "$trailer"; } >"$t/subtasks/s1.trailer.md" && rm "$t/subtasks/s1.md"
stop pass

# a reply that ends on a question: blocked once, in the lead and in a worker; code, quotes and an earlier question do
# not count
printf -- '---\nkind: task\nname: bridge\nlead: robots-sim/renderer:bridge\n---\n# bridge\n' >"$t/task.md"
ask() {  # ask <expected: block|pass> <reply> [<stop_hook_active>] [VAR=value...]: the lead's Stop event with that reply
  # (session $session, q-1 by default)
  local expected=$1 reply=$2 active=${3:-false} out got
  shift 3 2>/dev/null || shift $#
  out=$(python3 -c 'import json, sys; print(json.dumps({"session_id": sys.argv[3], "hook_event_name": "Stop",
    "stop_hook_active": sys.argv[2] == "true", "last_assistant_message": sys.argv[1]}))' \
    "$reply" "$active" "${session:-q-1}" |
    env -i PATH=/usr/bin:/bin HOME="$sandbox" XDG_STATE_HOME="$sandbox/state" CLAUDE_PROJECT_DIR="$w" \
      WS_HOME="$sandbox" WS_TASK=renderer/bridge WS_SUBTASK= "$@" "$hook")
  if [[ $out == *'"decision": "block"'* ]]; then got=block
  elif [[ -z $out ]]; then got=pass
  else got="other: $out"; fi
  [[ $got == "$expected" ]] || { echo "FAIL ($LINENO): expected $expected for '$reply', got $got: $out"; failed=1; }
  last=$out
}
ask block $'Done: the reader.\n\nShould the bridge keep the old names?'
[[ $last == *'ws task inbox add renderer/bridge --type <gate|contract|decision-batch|criterion|approval>'* &&
  $last == *decision-batch* ]] || { echo "FAIL: the lead is sent to the inbox ($last)"; failed=1; }
ask pass $'Done: the reader.\n\nShould the bridge keep the old names?' true    # once in a row only
ask block $'Which one do you want: **A** or **B?**'                               # emphasis around the mark
ask pass $'Done.\n\n```sh\nws task show renderer/bridge   # what next?\n```'
ask pass $'Done.\n\n> Why not B?\n'
ask pass 'Done: the guard now refuses `ask?`'
ask pass $'Should it keep the old names? I asked the lead; it said yes.\n\nDone.'
ask pass ''
ask pass 'Anything else?' false WS_TASK_STOP=off
ask pass 'Anything else?' false WS_TASK=
ask block $'Done.\n\nShall I go on?' false WS_SUBTASK=s1                          # a worker: sent to the lead
[[ $last == *SendMessage* && $last == *'robots-sim/renderer:bridge'* && $last != *'ws task inbox add'* ]] ||
  { echo "FAIL: the worker is sent to the lead ($last)"; failed=1; }
# no last_assistant_message: the transcript's last assistant message with text
transcript=$sandbox/transcript.jsonl
printf '%s\n' '{"type": "assistant", "message": {"content": [{"type": "text", "text": "Shall I go on?"}]}}' \
  '{"type": "user", "message": {"content": "yes"}}' \
  '{"type": "assistant", "message": {"content": [{"type": "text", "text": "Done. Merge it now?"}]}}' \
  '{"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Bash"}]}}' >"$transcript"
out=$(echo "{\"session_id\": \"q-2\", \"stop_hook_active\": false, \"transcript_path\": \"$transcript\"}" |
  env -i PATH=/usr/bin:/bin HOME="$sandbox" CLAUDE_PROJECT_DIR="$w" WS_HOME="$sandbox" WS_TASK=renderer/bridge "$hook")
[[ $out == *'"decision": "block"'* ]] || { echo "FAIL: the transcript's last reply ($out)"; failed=1; }
printf '%s\n' '{"type": "assistant", "message": {"content": [{"type": "text", "text": "Done."}]}}' >>"$transcript"
out=$(echo "{\"session_id\": \"q-2\", \"stop_hook_active\": false, \"transcript_path\": \"$transcript\"}" |
  env -i PATH=/usr/bin:/bin HOME="$sandbox" CLAUDE_PROJECT_DIR="$w" WS_HOME="$sandbox" WS_TASK=renderer/bridge "$hook")
[[ -z $out ]] || { echo "FAIL: the transcript's last reply asks nothing ($out)"; failed=1; }
# a worker blocked for its notes, then ending on a question: stop_hook_active is set, the question still blocks once
rm "$t/subtasks/s1.trailer.md"
subtask '<!-- what is done -->'
session=w-1 ask block 'Done.' false WS_SUBTASK=s1
[[ $last == *'Handoff notes'* ]] || { echo "FAIL: the worker is blocked for its notes ($last)"; failed=1; }
session=w-1 ask block $'Notes written.\n\nShall I push it?' true WS_SUBTASK=s1
[[ $last == *SendMessage* ]] || { echo "FAIL: a question after a notes block ($last)"; failed=1; }
session=w-1 ask block $'Notes written.\n\nShall I push it?' true WS_SUBTASK=s1    # not again: on to the notes
[[ $last == *'Handoff notes'* && $last != *SendMessage* ]] || { echo "FAIL: one question block ($last)"; failed=1; }

[[ $failed == 0 ]] && echo 'task-stop.py: notes, tests, the cache, the escape, the triggers, who is checked, the question'

exit $failed
