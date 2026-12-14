#!/usr/bin/env bash
# task-stop.py in a sandbox workspace: a worker stops only with its handoff notes written and its tests passing; a
# passing run is not repeated while the repository does not change; the escape after three blocks; the ci triggers
# when the subtask has no test command; the lead, a parked subtask and a session without a task stop freely; a trackable subtask file is read the same.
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

[[ $failed == 0 ]] && echo 'task-stop.py: notes, tests, the cache, the escape, the triggers, who is checked'
exit $failed
