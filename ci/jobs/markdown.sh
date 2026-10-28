#!/usr/bin/env bash
# Links, anchors and structure of the changed markdown files, and their mermaid diagrams when the Mermaid CLI is
# installed; first, the linter fails on an empty file and on one holding only frontmatter. Without a change list (--all, or named): the workspace's own docs (CLAUDE.md, .claude/, adrs/, docs/adr/,
# repports/README.md, repports/claude/) the tool's (the ws package: README, doc, scripts, ci,
# plugins) and what ~/ws keeps (README, CLAUDE.md, and its docs, plans and repports while they last). Package plans, docs and decks belong to their package sessions.
set -uo pipefail
linter=$WS_TOOL/scripts/linters/markdown.py
mermaid=$WS_TOOL/scripts/linters/mermaid.sh
[[ -f $linter ]] || { echo "   missing $linter"; exit 1; }
status=0
# A file left empty, or with only its frontmatter, by a script that opened it before its text was ready: a problem;
# a document after its frontmatter is kept, even one ending with a rule (---).
sandbox=$(mktemp -d)
trap 'rm -rf "$sandbox"' EXIT
: >"$sandbox/empty.md"
printf -- '---\nstatus: draft\n---\n\n' >"$sandbox/front.md"
printf -- '---\nstatus: draft\n---\n# Kept\n' >"$sandbox/kept.md"
printf -- '---\nstatus: draft\n---\n# Ruled\n\nSome text.\n\n---\n' >"$sandbox/ruled.md"
out=$(cd "$sandbox" && python3 "$linter" --quiet empty.md front.md kept.md ruled.md)
if [[ $out != *'empty.md:1: empty file'* || $out != *'front.md:1: only frontmatter'* || $out == *kept.md* ||
      $out == *ruled.md* ]]; then
  echo "   the linter does not report exactly the empty and the frontmatter-only file:"; sed 's/^/     /' <<<"$out"
  status=1
fi
cd "${WS_ROOT:-$WS_TOOL}" || exit 1   # --tooling: no workspace, only the tool
mapfile -t files < <(grep '\.md$' "${CHANGED_FILES_FILE:-/dev/null}" | grep -v '^src/' | sed "s|^~ws/|$WS_TOOL/|")
if ((${#files[@]} == 0)); then
  mapfile -t files < <(
    [[ -n $WS_ROOT ]] && find CLAUDE.md .claude adrs docs/adr repports/README.md repports/claude -name '*.md' \
      -not -path '*/out/*' -not -path '*/node_modules/*' 2>/dev/null
    (cd "$WS_TOOL" && find README.md doc scripts ci plugins templates -name '*.md' \
      -not -path '*/out/*' -not -path '*/node_modules/*' 2>/dev/null) | sed "s|^|$WS_TOOL/|"
    (cd "$WS_HOME" && find README.md CLAUDE.md docs plans repports -name '*.md' \
      -not -path '*/out/*' -not -path '*/node_modules/*' 2>/dev/null) | sed "s|^|$WS_HOME/|")
fi
existing=()
for f in "${files[@]}"; do [[ -f $f ]] && existing+=("$f"); done
((${#existing[@]})) || { echo "   no markdown file"; exit $status; }
report=$(python3 "$linter" --quiet "${existing[@]}") || status=1
head -20 <<<"$report" | sed 's/^/   /'
(($(wc -l <<<"$report") > 20)) && echo "   ... $(($(wc -l <<<"$report") - 20)) more lines"
mapfile -t diagrams < <(grep -l '^```mermaid' "${existing[@]}" 2>/dev/null)
if ((${#diagrams[@]})); then
  if [[ ! -x $mermaid ]]; then
    echo "   missing $mermaid"
    status=1
  elif command -v mmdc >/dev/null 2>&1 || [[ -x $HOME/.local/bin/mmdc ]]; then
    "$mermaid" "${diagrams[@]}" | tail -1 | sed 's/^/   /' || status=1
  else
    echo "   Mermaid CLI not installed: ${#diagrams[@]} file(s) with diagrams not checked (install: scripts/README.md)"
  fi
fi
exit $status
