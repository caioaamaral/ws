#!/usr/bin/env bash
# The Claude Code plugins validate strictly: the tooling's marketplace (~/ws/.claude/plugins) and each plugin in it,
# and the workspace's own .claude/plugins if it still has any; the skills' shell scripts parse.
set -uo pipefail
status=0
marketplace=$WS_TOOL/plugins/.claude-plugin/marketplace.json
[[ -f $marketplace ]] || { echo "   missing $marketplace"; status=1; }
[[ -d $WS_TOOL/plugins ]] || { echo "   missing $WS_TOOL/plugins"; status=1; }
for base in "$WS_TOOL/plugins" "$WS_ROOT/.claude/plugins"; do
  [[ -d $base ]] || continue   # a workspace's own plugins are optional
  cd "$base" || continue
  for target in . */; do
    if [[ $target == . ]]; then [[ -f .claude-plugin/marketplace.json ]] || continue
    else [[ -d $target/.claude-plugin ]] || continue; fi
    [[ $target == autoproj/ ]] && continue   # moved to the dotfiles (a user-level plugin): not this pipeline's
    out=$(claude plugin validate --strict "$target" 2>&1) || { echo "$out" | sed 's/^/   /'; status=1; continue; }
    echo "   $base/${target%/}: $(tail -1 <<<"$out")"
  done
done
# Scripts shipped in skills (ws:sanity's check.sh) parse.
while IFS= read -r script; do
  bash -n "$script" || { echo "   $script does not parse"; status=1; }
done < <(find "$WS_TOOL/plugins" -path '*/skills/*' -name '*.sh')
exit $status
