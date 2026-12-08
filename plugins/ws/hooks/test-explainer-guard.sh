#!/usr/bin/env bash
# Feeds sample tool calls to explainer-guard.py as the explainer (its agent_type, or WS_EXPLAINER set) and checks its
# decision: PASS or BLOCK; and that every other session and subagent passes whatever it calls.
hook=$(dirname "$0")/explainer-guard.py
failed=0
check() {  # check <expected> <tool> <json of tool_input> [<agent_type>|env|none]
  local expected=$1 tool=$2 input=$3 who=${4-ws:explainer} rc got env=()
  [[ $who == env ]] && env=(WS_EXPLAINER=1)
  jq -n --arg t "$tool" --argjson i "$input" --arg a "$who" \
    '{hook_event_name: "PreToolUse", tool_name: $t, tool_input: $i} + (if $a == "env" or $a == "none" then {} else {agent_type: $a} end)' |
    env -u WS_EXPLAINER "${env[@]}" "$hook" 2>/dev/null
  rc=$?
  got=$([[ $rc == 2 ]] && echo BLOCK || echo PASS)
  [[ $got == "$expected" ]] || { echo "FAIL: expected $expected, got $got: $tool $input ($who)"; failed=1; }
}
read_() { jq -n --arg p "$1" '{file_path: $p}'; }
# reading the code and the task's files
check PASS Read "$(read_ /w/src/renderer/points.cpp)"
check PASS Read "$(read_ /w/tasks/renderer/bridge/task.md)" env
check PASS Read "$(read_ /w/tasks/renderer/bridge/inbox/i7.md)"
check PASS Grep '{"pattern": "asks/", "path": "/w/src"}'
check PASS Glob '{"pattern": "**/*.cpp", "path": "/w/src/renderer"}'
# every other tool
for tool in Bash Write Edit MultiEdit NotebookEdit WebFetch WebSearch Agent Task TodoWrite mcp__x__y; do
  check BLOCK "$tool" '{"command": "ls"}'
  check BLOCK "$tool" '{"command": "ls"}' env
done
# other asks, the sessions' messages, transcripts
check BLOCK Read "$(read_ /w/tasks/renderer/bridge/inbox/i3/asks/a1.md)"
check BLOCK Read "$(read_ /w/tasks/renderer/bridge/inbox/i7/asks/a2.md)" env
check BLOCK Grep '{"pattern": "frame", "path": "/w/tasks/renderer/bridge/inbox/i3/asks"}'
check BLOCK Glob '{"pattern": "tasks/*/*/inbox/*/asks/*.md"}'
check BLOCK Read "$(read_ /w/.ws/agents/handoffs/x.md)"
check BLOCK Glob '{"pattern": "*.jsonl", "path": "/home/me/.claude/projects/-w"}'
# anyone else passes
check PASS Bash '{"command": "rm -rf build"}' none
check PASS Write '{"file_path": "/w/x"}' ws:reviewer
check PASS Read "$(read_ /w/tasks/renderer/bridge/inbox/i3/asks/a1.md)" Explore
[[ $failed == 0 ]] && echo 'explainer-guard.py: all cases pass'
exit $failed
