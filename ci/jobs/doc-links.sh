#!/usr/bin/env bash
# The links of every document (scripts/linters/doc-links.py), first on a scratch instance (never a real one) holding a
# workspace. Flagged: a whiteboard's document or folder link that leads nowhere, a missing file or anchor, a row of
# mdquill's table that is a link to nothing (a `~/` row too), a trackable file nothing can read. Not flagged: the
# links inside a whiteboard's notes or a configured symlinks-only folder, a heading with `<...>` in code, scratchpads/,
# a folder of the instance's [lint "links"] ignore (`./notes` too), the [source] clone, a .lint-markdown exemption,
# the nested workspace and the instance's row inside it, a row naming a folder, a link into src/. A document reached
# through two links is reported once, under its own name. The workspace's own run reads the instance's lists, unless
# it is isolated. The rows come from a fake `mdquill ls ROOT --json` when one is on PATH, the table of a scope it does
# not read too, else from the tables: also when `mdquill ls` fails, prints no JSON list or rows of another shape, and
# for a workspace with no scope of its own. Then the documents of the workspace under test (none with --tooling).
set -uo pipefail
linter=$WS_TOOL/scripts/linters/doc-links.py
[[ -f $linter ]] || { echo "   missing $linter"; exit 1; }
status=0
fail() { echo "   FAIL: $*"; status=1; }
sandbox=$(mktemp -d)
trap 'rm -rf "$sandbox"' EXIT
home=$sandbox/ws
# PATH without ~/.local/bin: no mdtrailer or mdtrack, so a trackable file cannot be read
lint() { env -i HOME="$sandbox" PATH=/usr/bin:/bin WS_HOME="$home" python3 "$linter" --quiet "$@" 2>&1; }
# the same with a fake mdquill on PATH: `ls` prints $sandbox/listed.json and keeps its arguments, or fails
lint_mdquill() {
  env -i HOME="$sandbox" PATH="$sandbox/fake:/usr/bin:/bin" WS_HOME="$home" python3 "$linter" --quiet "$@" 2>&1
}
mkdir -p "$sandbox/fake"
cat >"$sandbox/fake/mdquill" <<FAKE
#!/bin/sh
printf '%s\n' "\$*" >"$sandbox/mdquill-args"
[ -f "$sandbox/mdquill-fails" ] && { echo "mdquill: unknown command ls" >&2; exit 2; }
[ -f "$sandbox/mdquill-garbles" ] && { echo "usage: mdquill ..."; exit 0; }
cat "$sandbox/listed.json"
FAKE
chmod +x "$sandbox/fake/mdquill"
broken() { printf '# %s\n\n[old](nowhere.md)\n' "$1" >"$2"; }

mkdir -p "$home/.ws/mdquill" "$home/tools/.ws/mdquill" "$home/tools/plans" "$home/whiteboards/topic" \
  "$home/scratchpads" "$home/drafts" "$home/tools/drafts" "$home/notes" "$home/journal" "$home/tools/upstream" \
  "$home/fixtures/cases" "$home/src/pkg" "$home/docs" "$home/reports/run"
git config -f "$home/.ws/config" workspace.name lab
git config -f "$home/.ws/config" workspace.kind instance
git config -f "$home/.ws/config" workspace.tools.path tools
git config -f "$home/.ws/config" lint.links.ignore drafts
git config -f "$home/.ws/config" --add lint.links.ignore ./notes
git config -f "$home/.ws/config" lint.links.symlinks-only journal
git config -f "$home/tools/.ws/config" workspace.name tools
git config -f "$home/tools/.ws/config" workspace.kind packages
git config -f "$home/tools/.ws/config" source.path upstream
printf '# Plan\n\n## Reports: `repports/<package>/<report>/`, or a whiteboard\n' >"$home/tools/plans/plan.md"
printf '# Lab\n\n[the plan](tools/plans/plan.md#reports-repportspackagereport-or-a-whiteboard)\n[gone](tools/plans/plan.md#nope)\n' \
  >"$home/README.md"
ln -s ../../tools/plans/archived.md "$home/whiteboards/topic/contract.md"
ln -s ../../tools/plans/plan.md "$home/whiteboards/topic/plan.md"
ln -s ../../reports/gone "$home/whiteboards/topic/report-gone"
broken Notes "$home/whiteboards/topic/notes.md"
broken Journal "$home/journal/day.md"
ln -s ../tools/plans/archived.md "$home/journal/old.md"
broken Scratch "$home/scratchpads/scratch.md"
broken Draft "$home/drafts/draft.md"
broken Draft "$home/tools/drafts/draft.md"
broken Note "$home/notes/note.md"
broken Upstream "$home/tools/upstream/README.md"
broken Case "$home/fixtures/cases/prompt.md"
printf 'no-links cases/*\n' >"$home/fixtures/.lint-markdown"
broken Package "$home/src/pkg/README.md"
ln -s ../src/pkg/README.md "$home/docs/pkg.md"
broken Run "$home/reports/run/README.md"
ln -s ../reports/run/README.md "$home/docs/run.md"
ln -s run.md "$home/docs/run2.md"
printf '# Todo\n' >"$home/docs/todo.trailer.md"
broken Tools "$home/tools/README.md"
ln -s gone.txt "$home/tools/brief.txt"
ln -s gone.txt "$home/tools/home-row.txt"
printf '# id\tkind\torigin\thash\tpath\nabc\thandoff\tmarked\t0\tbrief.txt\nabd\tpr\tmarked\t0\t~/ws/tools/home-row.txt\n' \
  >"$home/tools/.ws/mdquill/documents.tsv"
printf '# id\tkind\torigin\thash\tpath\nabe\treport\tmarked\t0\treports/run\nabf\thandoff\tmarked\t0\ttools/brief.txt\n' \
  >"$home/.ws/mdquill/documents.tsv"

out=$(lint "$home"); code=$?
[[ $code == 1 ]] || fail "the instance's problems exit 1 (got $code: $out)"
expect() { grep -qxF "$1" <<<"$out" || fail "$2 ($out)"; }
refuse() { grep -q "$1" <<<"$out" && fail "$2 ($out)"; }
expect 'whiteboards/topic/contract.md: a link to nothing: ../../tools/plans/archived.md' \
  "a whiteboard's document that links to nothing"
expect 'whiteboards/topic/report-gone: a link to nothing: ../../reports/gone' "a whiteboard's folder link to nothing"
expect 'journal/old.md: a link to nothing: ../tools/plans/archived.md' "a configured symlinks-only folder's link"
expect 'README.md:4: missing anchor: tools/plans/plan.md#nope' 'a missing anchor'
expect 'reports/run/README.md:3: missing file: nowhere.md' 'a document by its own name'
expect 'docs/todo.trailer.md: cannot read: a trackable file, and neither mdtrailer nor mdtrack is installed to read it' \
  'a trackable file nothing can read'
refuse '^README.md:3' "a heading with <...> in code keeps it in its anchor"
refuse 'notes.md' "a whiteboard's links are not checked, only its links that lead nowhere"
refuse 'journal/day.md' "a configured symlinks-only folder's links are not checked"
refuse 'whiteboards/topic/plan.md' "a whiteboard's document linked to a document is fine"
refuse 'scratch' 'scratchpads/ is left out'
refuse 'draft' "the instance's [lint \"links\"] ignore leaves drafts/ out"
refuse 'note.md' 'an ignore entry ./notes leaves notes/ out'
refuse 'prompt.md' 'a .lint-markdown exemption counts'
refuse 'pkg.md' 'a link into src/ is only checked for leading somewhere'
refuse 'docs/run' 'a document reached through links is reported once, under its own name'
refuse '^tools/' "the nested workspace and the instance's row inside it are left out"
refuse 'Error\|Traceback' 'a row naming a folder is no document to read'
[[ $(grep -c . <<<"$out") == 7 ]] || fail "six problems and the summary ($out)"

out=$(lint "$home/tools"); code=$?
[[ $code == 1 ]] || fail "the workspace's problems exit 1 (got $code: $out)"
expect 'README.md:3: missing file: nowhere.md' "the workspace's own run"
expect 'brief.txt: a link to nothing: gone.txt' "a row of mdquill's table that links to nothing"
expect 'home-row.txt: a link to nothing: gone.txt' 'a `~/` row of the table'
refuse 'upstream' 'the [source] clone is left out'
refuse 'draft' "the workspace reads the instance's ignore list"
ln -s gone.txt "$home/tools/listed.txt"
row() { printf '{"path": "%s", "kind": "pr", "origin": "marked", "id": "x", "scope": "%s", "state": "ok"}' "$1" "$2"; }
printf '[%s, %s, %s]\n' "$(row "$home/tools/listed.txt" "$home/tools/.ws/mdquill")" \
  "$(row "$home/tools/README.md" "$home/.ws/mdquill")" "$(row "$home/README.md" "$home/.ws/mdquill")" \
  >"$sandbox/listed.json"
out=$(lint_mdquill "$home/tools")
expect 'listed.txt: a link to nothing: gone.txt' "a row mdquill ls lists"
refuse 'brief.txt' "the rows come from mdquill ls, not the tables, when it reads their scopes"
refuse 'Error\|Traceback\|doc-links: mdquill' "a row outside ROOT is left out"
grep -qxF "ls $home/tools --json" "$sandbox/mdquill-args" ||
  fail "mdquill ls is given ROOT alone, its walk finds the scopes ($(cat "$sandbox/mdquill-args"))"
printf '[%s]\n' "$(row "$home/tools/listed.txt" "$home/.ws/mdquill")" >"$sandbox/listed.json"
out=$(lint_mdquill "$home/tools")
expect 'listed.txt: a link to nothing: gone.txt' "mdquill's rows are kept when it misses a scope"
expect 'brief.txt: a link to nothing: gone.txt' "the table of a scope mdquill does not read is read"
expect "doc-links: mdquill ls does not read $home/tools/.ws/mdquill: reading its table" "a scope mdquill misses is said"
for listed in '["listed.txt"]' '[{"path": "listed.txt", "scope": "/"}]' '[{"path": 3}]' '{}'; do
  printf '%s\n' "$listed" >"$sandbox/listed.json"
  out=$(lint_mdquill "$home/tools")
  expect 'brief.txt: a link to nothing: gone.txt' "a listing of another shape falls back to the tables ($listed)"
  refuse 'listed.txt\|Traceback' "a listing of another shape is not read ($listed)"
done
expect 'doc-links: mdquill ls prints no JSON list: reading the tables' "a listing that is no list is said"
touch "$sandbox/mdquill-garbles"
out=$(lint_mdquill "$home/tools")
expect 'brief.txt: a link to nothing: gone.txt' "mdquill ls printing no JSON falls back to the tables"
expect 'doc-links: mdquill ls prints no JSON list: reading the tables' "mdquill ls printing no JSON is said"
touch "$sandbox/mdquill-fails"
out=$(lint_mdquill "$home/tools")
expect 'brief.txt: a link to nothing: gone.txt' "a failing mdquill ls falls back to the tables"
expect 'doc-links: mdquill ls fails (exit 2: mdquill: unknown command ls): reading the tables' \
  "a failing mdquill ls is said, with its error"
rm "$sandbox/mdquill-fails" "$sandbox/mdquill-garbles"
mkdir -p "$home/solo/.ws"
git config -f "$home/solo/.ws/config" workspace.name solo
git config -f "$home/solo/.ws/config" workspace.isolated true
ln -s gone.txt "$home/solo/mine.txt"
printf '[%s]\n' "$(row "$home/solo/mine.txt" "$sandbox/.config/mdquill")" >"$sandbox/listed.json"
out=$(lint_mdquill "$home/solo")
expect 'mine.txt: a link to nothing: gone.txt' "mdquill ls is asked for a workspace with no scope of its own"
rm -r "$home/tools/listed.txt" "$home/solo"
git config -f "$home/tools/.ws/config" workspace.isolated true
out=$(lint "$home/tools")
expect 'drafts/draft.md:3: missing file: nowhere.md' "an isolated workspace ignores the instance's list"

rm "$home/whiteboards/topic/contract.md" "$home/whiteboards/topic/report-gone" "$home/journal/old.md" \
  "$home/tools/brief.txt" "$home/tools/home-row.txt" "$home/tools/drafts/draft.md" "$home/docs/todo.trailer.md"
sed -i '/#nope/d' "$home/README.md"
sed -i 's|nowhere.md|../../README.md|' "$home/reports/run/README.md"
sed -i 's|nowhere.md|plans/plan.md|' "$home/tools/README.md"
out=$(lint "$home") || fail "a clean instance passes ($out)"
out=$(lint "$home/tools") || fail "a clean workspace passes ($out)"
((status)) || echo "   the scratch instance's checks pass"

if [[ -n ${WS_ROOT:-} ]]; then
  report=$(env WS_HOME="$WS_HOME" python3 "$linter" --quiet "$WS_ROOT") || status=1
  head -20 <<<"$report" | sed 's/^/   /'
  (($(wc -l <<<"$report") > 20)) && echo "   ... $(($(wc -l <<<"$report") - 20)) more lines"
fi
exit $status
