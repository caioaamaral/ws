#!/usr/bin/env bash
# task-wait.py in a sandbox workspace, fed the events of Claude Code's hooks reference: a permission dialog written
# hidden and shown by its Notification, cleared by each event that follows it; an auto-mode refusal kept until the
# same call goes through or the user lets it go; a turn ending on a question, cleared when the fork works again or
# rewrites its reply; SessionEnd and a resume; a refusal under a newer wait coming back; nothing outside a task fork.
set -uo pipefail
here=$(cd "$(dirname "$0")" && pwd)
hook=$here/task-wait.py
sandbox=$(mktemp -d)
trap 'rm -rf "$sandbox"' EXIT
w=$sandbox/w
mkdir -p "$w/.ws" "$w/.claude" "$sandbox/state"
git config -f "$w/.ws/config" workspace.name robots-sim
echo '{"entrypoints": {}, "forks": {"f-1": {"name": "robots-sim:driver", "task": "renderer/bridge", "subtask": "s1"}}}' \
  >"$w/.claude/sessions.json"
file=$sandbox/state/ws/waits/f-1.json
failed=0
fail() { echo "FAIL ($1): $2"; failed=1; }

ev() {  # ev <event name> [<extra JSON fields>] [VAR=value...]: one event of the session f-1
  local name=$1 extra=${2:-} out
  shift; shift 2>/dev/null
  out=$(echo "{\"session_id\": \"f-1\", \"hook_event_name\": \"$name\"${extra:+, $extra}}" |
    env -i PATH=/usr/bin:/bin HOME="$sandbox" XDG_STATE_HOME="$sandbox/state" CLAUDE_PROJECT_DIR="$w" \
      WS_TASK=renderer/bridge WS_SUBTASK=s1 "$@" "$hook")
  [[ -z $out ]] || fail "$name" "printed something: $out"
}
field() {  # field <python expression on the wait w>: '-' without a file
  [[ -f $file ]] || { echo -; return; }
  python3 -c 'import json,sys; w=json.load(open(sys.argv[1])); print(eval(sys.argv[2]))' "$file" "$1"
}
expect() {  # expect <line> <expression> <value>
  local got
  got=$(field "$2")
  [[ $got == "$3" ]] || fail "$1" "$2: expected '$3', got '$got'"
}
push='"tool_name": "Bash", "tool_input": {"command": "git push --force-with-lease origin fix-x"}'
other='"tool_name": "Bash", "tool_input": {"command": "ls"}'
asks='"last_assistant_message": "Done the reader.\n\nShould I also push it?"'
tells='"last_assistant_message": "Done the reader; the push waits for the lead."'
in_code='"last_assistant_message": "The check:\n\n```\nok?\n```"'

# --- permission: hidden, then shown; each event that follows clears it
ev PermissionRequest "$push"
expect $LINENO "(w['kind'], w['shown'], w['what'], w['session'], w['workspace'], w['task'], w['subtask'])" \
  "('permission', False, 'Bash: git push --force-with-lease origin fix-x', 'robots-sim:driver', 'robots-sim', 'renderer/bridge', 's1')"
ev Notification '"notification_type": "idle_prompt"'
expect $LINENO "w['shown']" False
ev Notification '"notification_type": "permission_prompt"'
expect $LINENO "w['shown']" True
ev PreToolUse "$other"
expect $LINENO "w['kind']" permission
ev PostToolUse "$push"
expect $LINENO "w" -
for clearing in 'PostToolUseFailure' 'Stop' 'Interrupt' 'UserPromptSubmit' 'SessionEnd'; do
  ev PermissionRequest "$push"
  ev "$clearing" "$tells"
  [[ -f $file ]] && fail $LINENO "$clearing leaves a permission wait"
done

# --- denied: kept until the same call goes through, or wait clear
ev PermissionDenied "$push"', "tool_use_id": "t-1", "reason": "[Destructive or Unwanted Actions]"'
expect $LINENO "(w['kind'], w['shown'], w['what'])" \
  "('denied', True, 'Bash: git push --force-with-lease origin fix-x (auto mode: [Destructive or Unwanted Actions])')"
ev UserPromptSubmit
ev PreToolUse "$other"
ev PostToolUse "$other"
ev Stop "$tells"
expect $LINENO "w['kind']" denied
ev PostToolUse "$push"
expect $LINENO "w" -

# --- a refusal under a newer wait comes back when that one is cleared
ev PermissionDenied "$push"', "reason": "x"'
ev PermissionRequest "$other"
expect $LINENO "(w['kind'], w['below']['kind'])" "('permission', 'denied')"
ev PostToolUse "$other"
expect $LINENO "(w['kind'], 'below' in w)" "('denied', False)"
ev Stop "$asks"
expect $LINENO "(w['kind'], w['below']['kind'])" "('question', 'denied')"
ev UserPromptSubmit
expect $LINENO "w['kind']" denied
rm -f "$file"

# --- question: the last line of prose; cleared by work, or by a reply that asks nothing
ev Stop "$asks"
expect $LINENO "(w['kind'], w['what'], w['subtask'])" "('question', 'Should I also push it?', 's1')"
ev PreToolUse "$other"
expect $LINENO "w" -
ev Stop "$in_code"
expect $LINENO "w" -
ev Stop "$asks"
ev Stop "$tells"
expect $LINENO "w" -
ev Stop "$asks"
ev PostToolUse "$other"
expect $LINENO "w" -
ev Stop "$asks"
ev UserPromptSubmit
expect $LINENO "w" -
ev Stop "$asks" WS_SUBTASK=
expect $LINENO "w['subtask']" None
rm -f "$file"

# --- the session ends, and is resumed
ev Stop "$asks"
ev SessionEnd '"reason": "prompt_input_exit"'
expect $LINENO "(w['kind'], w['ended'])" "('question', True)"
ev SessionStart '"source": "startup"'
expect $LINENO "w['ended']" True
ev SessionStart '"source": "resume"'
expect $LINENO "w['ended']" False
ev PreToolUse "$other"
expect $LINENO "w" -
ev PermissionDenied "$push"', "reason": "x"'
ev SessionEnd
expect $LINENO "(w['kind'], w['ended'])" "('denied', True)"
rm -f "$file"

# --- a linked workspace root is written resolved, as the readers compare it
ln -s "$w" "$sandbox/linked"
ev Stop "$asks" CLAUDE_PROJECT_DIR="$sandbox/linked/"
expect $LINENO "(w['workspace_root'] == '$(cd "$w" && pwd -P)', w['session'], w['workspace'])" "(True, 'robots-sim:driver', 'robots-sim')"
rm -f "$file"

# --- outside a task fork, or turned off: nothing
for unset in 'WS_TASK=' 'WS_TASK_WAIT=off'; do
  ev PermissionDenied "$push"', "reason": "x"' "$unset"
  ev Stop "$asks" "$unset"
  [[ -f $file ]] && fail $LINENO "$unset writes a wait"
done
[[ $(echo 'not json' | WS_TASK=x XDG_STATE_HOME="$sandbox/state" "$hook"; echo $?) == 0 ]] || fail $LINENO 'bad input exits 0'

((failed)) || echo 'task-wait.py: permission, denied, question, the refusal kept below, the end and the resume, a linked root, no task'
exit $failed
