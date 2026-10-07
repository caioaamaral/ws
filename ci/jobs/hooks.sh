#!/usr/bin/env bash
# The Claude Code hooks: the ws plugin's hooks/ folder and the workspace's .claude/hooks/ if it still exists. They
# compile, and their own test scripts (test-*.sh) pass.
set -uo pipefail
status=0
dirs=()
plugin_hooks=$WS_TOOL/plugins/ws/hooks
if [[ -d $plugin_hooks ]]; then dirs+=("$plugin_hooks"); else echo "   missing $plugin_hooks"; status=1; fi
[[ -d $WS_ROOT/.claude/hooks ]] && dirs+=("$WS_ROOT/.claude/hooks")
for dir in "${dirs[@]}"; do
  cd "$dir" || { status=1; continue; }
  count=0
  for hook in *.py; do
    [[ -e $hook ]] || continue
    count=$((count + 1))
    [[ -x $hook ]] || { echo "   $dir/$hook is not executable"; status=1; }
    python3 -m py_compile "$hook" || status=1
  done
  for test in test-*.sh; do
    [[ -e $test ]] || continue
    "./$test" | sed 's/^/   /' || status=1
  done
  rm -rf __pycache__
  echo "   $dir: $count hook(s)"
done
exit $status
