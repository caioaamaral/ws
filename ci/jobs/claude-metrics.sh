#!/usr/bin/env bash
# claude-metrics: its tests on a fixture (lib/claude_metrics/tests/fixture, a small raw/ made by hand): a reply
# counted once, a fork's own part, a turn's sums, queued messages, compactions, eval runs kept apart, two builds giving
# the same tables, two builds at once, the timeline (written fresh, no two names on one file), the datasets, the hook
# (no free text on any event, the status cache read once, the copy detached), the copies, the receiver
# dropping the account's ids. Then the ws plugin's hook as Claude Code runs it, on each of its events: silent on
# stdout (SessionStart's and UserPromptSubmit's stdout would reach the session), exit 0 and under a second each, in a
# workspace with no metrics/ yet, in one whose metrics/ cannot be written, and outside a workspace (nothing written).
set -uo pipefail
status=0
fail() { echo "   FAIL: $*"; status=1; }
out=$(cd "$WS_TOOL/lib" && python3 -m unittest discover -s claude_metrics/tests -t . 2>&1) || status=1
grep -E '^(Ran |OK|FAILED)' <<<"$out" | sed 's/^/   /'
((status)) && sed 's/^/   /' <<<"$out" | head -40

sandbox=$(mktemp -d)
trap 'chmod -R u+w "$sandbox"; rm -rf "$sandbox"' EXIT
mkdir -p "$sandbox/w/.ws" "$sandbox/ro/.ws" "$sandbox/plain" "$sandbox/run" "$sandbox/user/.local/bin"
# The hooks run claude-metrics from PATH, else ~/.local/bin: the tool under test, as uv's install would put it there.
ln -s "$WS_TOOL/bin/claude-metrics" "$sandbox/user/.local/bin/claude-metrics"
touch "$sandbox/w/.ws/config" "$sandbox/ro/.ws/config"
chmod 555 "$sandbox/ro"
hooks=$WS_TOOL/plugins/ws/hooks/hooks.json
events=$(python3 -c 'import json, sys
for event, entries in json.load(open(sys.argv[1]))["hooks"].items():
    for entry in entries:
        for hook in entry["hooks"]:
            if "claude-metrics hook" in hook["command"]:
                print(event + "\t" + hook["command"])' "$hooks")
[[ $(wc -l <<<"$events") == 10 ]] || fail "hooks.json: claude-metrics hook on 10 events ($(wc -l <<<"$events"))"
# Every free-text field of the hooks reference, and one no Claude Code has yet.
texts='"prompt":"secret","compact_summary":"secret","error_details":"secret","last_assistant_message":"secret",'
texts+='"message":"secret","custom_instructions":"secret","tool_input":{"c":"secret"},"later_field":"secret"'
while IFS=$'\t' read -r event command; do
  for project in w ro plain; do
    start=$(date +%s%N)
    stdout=$(printf '{"hook_event_name":"%s","session_id":"ci-%s",%s}' "$event" "$project" "$texts" |
      env -u WS_TARGET -u WS_ACTIVE CLAUDE_PROJECT_DIR="$sandbox/$project" CLAUDE_PLUGIN_ROOT="$WS_TOOL/plugins/ws" \
        HOME="$sandbox/user" XDG_RUNTIME_DIR="$sandbox/run" WS_HOME="$sandbox/home" PATH=/usr/bin:/bin \
        sh -c "$command" 2>/dev/null)
    code=$? ms=$((($(date +%s%N) - start) / 1000000))
    ((code == 0)) || fail "$event in $project: exit $code"
    [[ -z $stdout ]] || fail "$event in $project: printed on stdout ($stdout)"
    ((ms < 1000)) || fail "$event in $project: took $ms ms"
  done
done <<<"$events"
[[ $(cat "$sandbox"/w/metrics/raw/hooks/*.jsonl 2>/dev/null | wc -l) == 10 ]] || fail 'the 10 events recorded in w/metrics/'
grep -q secret "$sandbox"/w/metrics/raw/hooks/*.jsonl 2>/dev/null && fail "a free-text field recorded"
[[ -e $sandbox/plain/metrics || -e $sandbox/home ]] && fail 'outside a workspace, something was written'
((status)) || echo "   the plugin's hook on 10 events: silent, exit 0, under a second; outside a workspace, nothing"
exit $status
