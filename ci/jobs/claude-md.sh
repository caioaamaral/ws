#!/usr/bin/env bash
# CLAUDE.md (the workspace's, and ~/ws's if any) names only skills that exist: in the tooling plugins
# (~/ws/.claude/plugins), the workspace's own plugins, or the user's caioaamaral plugin.
set -uo pipefail
status=0
count=0
for claude_md in "$WS_ROOT/CLAUDE.md" "$WS_HOME/CLAUDE.md"; do
  [[ -f $claude_md ]] || continue
  for skill in $(grep -oE '`(autoproj|ws|linter|caioaamaral):[a-z-]+`' "$claude_md" | tr -d '`' | sort -u); do
    plugin=${skill%%:*} name=${skill#*:}
    count=$((count + 1))
    found=false
    for dir in "$WS_TOOL/plugins" "$WS_ROOT/.claude/plugins" "$HOME/.claude/skills"; do
      # skills/<name>/ or one category level down, skills/<category>/<name>/, as the plugin loader reads them
      for file in "$dir/$plugin/skills/$name/SKILL.md" "$dir/$plugin"/skills/*/"$name/SKILL.md"; do
        [[ -f $file ]] && found=true
      done
    done
    $found || { echo "   $claude_md names $skill, which has no SKILL.md"; status=1; }
  done
done
echo "   $count skill names checked"
exit $status
