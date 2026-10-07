#!/usr/bin/env bash
# scope: workspace
# Calls Claude (haiku, a few cents; only with run --live): in a workbench copy of the workspace, Claude Code prints
# no warning about the allow rules at start, and the hook lets a read-only git -C command run without a prompt.
set -uo pipefail
workbench=$WS_TOOL/scripts/lib/workbench.sh
[[ -f $workbench ]] || { echo "   missing $workbench"; exit 1; }
source "$workbench"
workbench_create
status=0
warnings=$(cd "$WB" && claude -p --model haiku --settings "$WB/.claude/settings.json" --no-session-persistence \
  --max-turns 1 'reply ok' 2>&1 >/dev/null | grep -c 'allow rule')
[[ $warnings == 0 ]] || { echo "   FAIL: $warnings allow-rule warning(s) at start"; status=1; }
package=$(cd "$WB/src" && for p in */; do [[ -d $p.git ]] && { echo "${p%/}"; break; }; done)
id=$(uuidgen)
WB_MODEL=haiku claude_run "$WB" "$id" "Run exactly this Bash command once and nothing else, then stop: git -C src/$package status --short" \
  --max-turns 2 >/dev/null
python3 -c 'import json, sys; sys.exit(1 if json.load(open(sys.argv[1])).get("permission_denials") else 0)' \
  "$WB/.runs/$id.json" || { echo "   FAIL: git -C src/$package status was denied"; status=1; }
((status)) || echo "   no start-up warnings; git -C src/$package status ran without a prompt"
exit $status
