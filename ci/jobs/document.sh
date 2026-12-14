#!/usr/bin/env bash
# ws document, in a sandbox WS_HOME with a workspace and the instance: mv moves a folder and a file with every link to
# it rewritten (relative, reference, home-relative), leaves code and the packages alone, keeps the moved file's own
# links, moves with git mv (into an ignored folder, a plain move, the old path out of the index), and to
# <name>.trailer.md runs mdtrack init (refused without mdtrack); the git setup that
# `ws bootstrap` runs sets the merge and diff drivers once; lint-markdown reads a trackable file through mdtrailer cat;
# write gives each document its row in the workspace's table of documents, and mv takes the row along.
# mdquill, mdtrack and mdtrailer are small fakes here, so the checks need none installed.
set -uo pipefail
status=0
fail() { echo "   FAIL: $*"; status=1; }
document=("$WS_TOOL/bin/ws" document)
linter=$WS_TOOL/scripts/linters/markdown.py

sandbox=$(mktemp -d)
trap 'rm -rf "$sandbox"' EXIT
home=$sandbox/home tools=$sandbox/tools
w=$home/ws/robots-sim
mkdir -p "$tools" "$w/.ws" "$w/plans/arm" "$w/repports/arm/grip" "$w/src/arm" "$home/ws/whiteboards"
git config -f "$w/.ws/config" workspace.name robots-sim

# The fakes: init renames to .trailer.md and adds a trailer, cat drops it, git-setup sets the merge driver.
cat >"$tools/mdtrack" <<'EOF'
#!/usr/bin/env bash
case $1 in
  init) new=${2%.md}.trailer.md; mv "$2" "$new"; printf '\n<!-- trailer v1\n# history\n## first version\n-->\n' >>"$new"
        echo "$new: trackable, round 1" ;;
  cat) sed '/^<!-- trailer v1$/,$d' "$2" | sed '$ { /^$/d }' ;;
  git-setup) git -C "$2" config merge.mdtrack.driver 'mdtrack merge-driver %O %A %B %P'
             echo '*.trailer.md merge=mdtrack' >>"$2/.gitattributes" ;;
  *) exit 2 ;;
esac
EOF
printf '#!/usr/bin/env bash\n[[ $1 == cat ]] && exec mdtrack cat "$2"\nexit 2\n' >"$tools/mdtrailer"
# mdquill: kinds are the folders of the instance's scope (--json with their extends), write needs MDQUILL_VIA,
# writes the frontmatter and title and adds the row (kind, then path) to the table of the scope --config-dir names;
# retrack moves a row's path, or says the file has none. --scope and --scopes are refused, as mdquill 0.2 does.
cat >"$tools/mdquill" <<'EOF'
#!/usr/bin/env bash
scope=$HOME/ws/.ws/mdquill
for arg in "$@"; do
  [[ $arg == --scope || $arg == --scopes ]] && { echo "mdquill: $arg is gone" >&2; exit 2; }
done
case $1 in
  retrack) table=$(awk -F '\t' -v p="$2" '$2 == p { print FILENAME; exit }' $(find "$HOME" -name documents.tsv) /dev/null)
           [[ -n $table ]] || { echo "mdquill: $2 has no row in its scopes' tables" >&2; exit 1; }
           awk -v old="$2" -v new="$3" -F '\t' -v OFS='\t' '$2 == old { $2 = new } 1' "$table" >"$table.new" &&
             mv "$table.new" "$table" ;;
  kinds) if [[ -z ${2:-} ]]; then echo 'kind state scope'; ls "$scope/kinds"
         elif [[ -d $scope/kinds/$2 ]]; then
           base=$(sed -n 's/^extends: //p' "$scope/kinds/$2/kind.yaml" 2>/dev/null)
           echo "{\"kind\": \"$2\", \"extends\": [${base:+\"$base\"}]}"
         else echo "mdquill: $2 is not a kind here" >&2; exit 2; fi ;;
  write) [[ ${MDQUILL_VIA:-} == 'ws document write' ]] || exit 1
         [[ $5 == --config-dir && -d $6 ]] || { echo "mdquill: no --config-dir folder: $*" >&2; exit 1; }
         printf -- '---\nkind: %s\n---\n\n# %s\n' "$2" "$4" >"$3"; printf '%s\t%s\n' "$2" "$3" >>"$6/documents.tsv"
         printf 'wrote %s\n\nvoice: %s\n' "$3" "$2" ;;
  *) exit 2 ;;
esac
EOF
chmod +x "$tools/mdtrack" "$tools/mdtrailer" "$tools/mdquill"
run() { env -i HOME="$home" WS_HOME="$home/ws" PATH="$1:/usr/bin:/bin" "${@:2}"; }
with=$tools without=/nonexistent

cat >"$w/plans/arm/plan.md" <<'EOF'
# Arm

The [grip report](../../repports/arm/grip/README.md#runs), [its folder](../../repports/arm/grip/), [ref][g].

[g]: ../../repports/arm/grip/run.sh

`[code](../../repports/arm/grip/README.md)`
EOF
printf '# Grip\n\n## Runs\n\n[The plan](../../../plans/arm/plan.md)\n' >"$w/repports/arm/grip/README.md"
echo 'echo grip' >"$w/repports/arm/grip/run.sh"
printf '[grip](../../repports/arm/grip/README.md)\n' >"$w/src/arm/README.md"
printf '[grip](~/ws/robots-sim/repports/arm/grip/run.sh)\n' >"$home/ws/whiteboards/todo.md"
git -C "$w" init -q && git -C "$w" add -A && git -C "$w" -c user.name=ci -c user.email=ci@ci commit -qm init

# A folder: every link follows it, code and packages stay.
out=$(run $without "${document[@]}" mv -n "$w/repports/arm/grip" "$w/experiments/arm/")
[[ $out == *'would move'*'links: ~/ws/robots-sim/plans/arm/plan.md'* && -d $w/repports/arm/grip ]] ||
  fail "mv -n lists the changes and changes nothing: $out"
run $without "${document[@]}" mv "$w/repports/arm/grip" "$w/experiments/arm/" >/dev/null || fail 'mv a folder'
plan=$(cat "$w/plans/arm/plan.md")
[[ $plan == *'(../../experiments/arm/grip/README.md#runs)'* && $plan == *'(../../experiments/arm/grip/)'* &&
  $plan == *'[g]: ../../experiments/arm/grip/run.sh'* ]] || fail "mv rewrites inline, folder and reference links: $plan"
[[ $plan == *'`[code](../../repports/arm/grip/README.md)`'* ]] || fail 'mv leaves links in code alone'
grep -q 'repports' "$w/src/arm/README.md" || fail 'mv leaves the packages alone'
grep -q '(~/ws/robots-sim/experiments/arm/grip/run.sh)' "$home/ws/whiteboards/todo.md" ||
  fail "mv rewrites the instance's links, ~/ form kept: $(cat "$home/ws/whiteboards/todo.md")"
[[ $(git -C "$w" status --short) == *'R  repports/arm/grip/run.sh -> experiments/arm/grip/run.sh'* ]] ||
  fail "mv uses git mv for tracked files: $(git -C "$w" status --short)"
git -C "$w" -c user.name=ci -c user.email=ci@ci commit -qm moved
echo 'archived/' >>"$w/.gitignore"
git -C "$w" add .gitignore && git -C "$w" -c user.name=ci -c user.email=ci@ci commit -qm ignore
run $without "${document[@]}" mv "$w/experiments/arm/grip/run.sh" "$w/archived/" >/dev/null || fail 'mv into an ignored folder'
[[ -f $w/archived/run.sh && $(git -C "$w" diff --cached --name-status) == 'D	experiments/arm/grip/run.sh' ]] ||
  fail "mv into an ignored folder takes the old path out of the index, stages nothing there: $(git -C "$w" diff --cached --name-status)"
run $without "${document[@]}" mv "$w/archived/run.sh" "$w/experiments/arm/grip/" >/dev/null && git -C "$w" add -A

# A file to a trackable file in a new folder: its own links follow, mdtrack init runs.
out=$(run $without "${document[@]}" mv "$w/plans/arm/plan.md" "$w/plans/arm/plan/plan.trailer.md" 2>&1) &&
  fail 'mv to a .trailer.md without mdtrack is refused'
[[ $out == *'uv tool install'* && -f $w/plans/arm/plan.md ]] || fail "the refusal names the install and moves nothing: $out"
run $with "${document[@]}" mv "$w/plans/arm/plan.md" "$w/plans/arm/plan/plan.trailer.md" >/dev/null || fail 'mv to a .trailer.md'
new=$w/plans/arm/plan/plan.trailer.md
[[ -f $new ]] && grep -q '^<!-- trailer v1$' "$new" || fail 'mv runs mdtrack init'
grep -q '(../../../experiments/arm/grip/README.md#runs)' "$new" || fail "mv keeps the moved file's own links: $(cat "$new")"
grep -q '(../../../plans/arm/plan/plan.trailer.md)' "$w/experiments/arm/grip/README.md" ||
  fail "mv points links at the trackable file: $(cat "$w/experiments/arm/grip/README.md")"
run $with "${document[@]}" mv "$w/experiments/arm/grip/run.sh" "$new" 2>/dev/null && fail 'mv onto an existing file is refused'

# lint-markdown reads the document alone; without the tools a trackable file is a problem.
printf '# Doc\n\n<!-- trailer v1\n# history\n## first version\n-->\n' >"$sandbox/doc.trailer.md"
out=$(run $with python3 "$linter" "$sandbox/doc.trailer.md" "$new")
[[ $out == *'2 file(s), 0 problem(s)'* ]] || fail "lint-markdown through mdtrailer cat: $out"
out=$(run $without python3 "$linter" "$sandbox/doc.trailer.md")
[[ $out == *'neither mdtrailer nor mdtrack'*'1 problem(s)'* ]] || fail "lint-markdown without the tools: $out"

# The git setup ws bootstrap runs: the repositories holding a trackable file, packages excluded, once.
git -C "$w/src/arm" init -q && cp "$sandbox/doc.trailer.md" "$w/src/arm/"
out=$(run $with "${document[@]}" --setup)
[[ $out == *'set ~/ws/robots-sim: merge driver, diff driver (mdtrailer cat)'* && $out != *src/arm* ]] ||
  fail "the git setup sets the workspace's repository, not the package's: $out"
[[ $(git -C "$w" config diff.mdtrailer.textconv) == 'mdtrailer cat' && -n $(git -C "$w" config merge.mdtrack.driver) ]] &&
  grep -qx '\*.trailer.md diff=mdtrailer' "$w/.gitattributes" && grep -qx '\*.trailer.md merge=mdtrack' "$w/.gitattributes" ||
  fail 'the git setup writes both drivers and both attributes'
[[ -z $(run $with "${document[@]}" --setup) ]] || fail 'the git setup a second time changes nothing'
[[ $(run $without "${document[@]}" --setup) == *'note: mdtrack is not installed'* ]] || fail 'the git setup without the tools says so'

[[ $(git config -f "$home/.config/mdquill/config" lookup.dirs) == '.mdquill .ws/mdquill' ]] ||
  fail "the setup adds .ws/mdquill to mdquill's [lookup] dirs"

# write: the instance's roles, a report folder from its template, an issue file, every kind checked first.
i=$home/ws/.ws
mkdir -p "$i"
git config -f "$i/config" role.report.path 'experiments/<package>/<name>/'
git config -f "$i/config" role.report.kind report
git config -f "$i/config" role.report.shape folder
git config -f "$i/config" role.report.track true
git config -f "$i/config" role.issue.path 'issues/<package>/<number>-<name>.md'
git config -f "$i/config" role.issue.kind issue
git config -f "$i/config" role.plan.path 'plans/<package>/<name>/'
git config -f "$i/config" role.plan.kind plan
git config -f "$i/config" role.plan.shape folder
git config -f "$i/config" role.task.path 'tasks/<package>/<name>/'
git config -f "$i/config" role.task.kind task
git config -f "$i/config" role.task.shape folder
git config -f "$i/config" role.task.made-by 'ws task new'
mkdir -p "$home/ws/templates/report" "$home/ws/templates/plan"
printf '# {{name}}\n\n- [The report](report-{{name}}.trailer.md)\n' >"$home/ws/templates/report/README.md"
printf -- '---\nkind: report\n---\n\n# {{name}}\n' >"$home/ws/templates/report/report-{{name}}.trailer.md"
printf '#!/usr/bin/env bash\n' >"$home/ws/templates/report/run.sh" && chmod +x "$home/ws/templates/report/run.sh"
printf -- '---\nkind: worklist\n---\n\n# {{name}}: work list\n' >"$home/ws/templates/plan/todo.trailer.md"
for kind in report check issue adr plan; do mkdir -p "$i/mdquill/kinds/$kind"; done
printf 'kind: check\nextends: report\n' >"$i/mdquill/kinds/check/kind.yaml"
write() { run $with env WS_TARGET="$w" "${document[@]}" write "$@"; }

# The setup guards the folder roles' kinds in the instance's scope (mdquill extends a guard to the variants), a
# made-by role's kind with its command, and leaves the others open.
run $with "${document[@]}" --setup >/dev/null
via() { git config -f "$i/mdquill/config" "kind.$1.via"; }
[[ $(via plan) == 'ws document write' && $(via report) == 'ws document write' && $(via task) == 'ws task new' &&
  -z $(via check) && -z $(via issue) && -z $(via adr) ]] ||
  fail "the setup guards plan, report and task only: $(cat "$i/mdquill/config" 2>&1)"
[[ -z $(run $with "${document[@]}" --setup) ]] || fail 'the guards a second time change nothing'
git config -f "$i/config" role.draft.kind task
git config -f "$i/config" role.draft.shape folder
out=$(run $with "${document[@]}" --setup)
[[ $out == *"share the kind 'task' but not its command"* && $(via task) == 'ws task new' ]] ||
  fail "two roles of one kind with different commands: a note, the guard left: $out"
git config -f "$i/config" --remove-section role.draft

out=$(write report reach --package arm --kind check)
r=$w/experiments/arm/reach
[[ -f $r/report-reach.trailer.md && -x $r/run.sh ]] && grep -q '^kind: check$' "$r/report-reach.trailer.md" &&
  grep -q '^<!-- trailer v1$' "$r/report-reach.trailer.md" || fail "write: a report folder, its document a trackable check: $(ls -A "$r" 2>&1)"
grep -q '(report-reach.trailer.md)' "$r/README.md" || fail 'write: the template files copied, {{name}} filled in'
[[ $out == *'voice: check'* && $out != *wrote* ]] || fail "write prints mdquill's guidelines: $out"
write report reach2 --package arm --kind adr >/dev/null 2>&1 && fail "write: a --kind that does not extend the role's is refused"
[[ -e $w/experiments/arm/reach2 ]] && fail 'write: nothing is made when a kind is refused'
write report reach --package arm >/dev/null 2>&1 && fail 'write: an existing document is refused'
write report reach3 >/dev/null 2>&1 && fail 'write: <package> without --package is refused'
out=$(write plan arm2 --package arm 2>&1) && fail 'write: a kind mdquill lacks is refused'
[[ $out == *"no kind 'worklist'"* && ! -e $w/plans/arm/arm2 ]] || fail "write names the missing kind and makes nothing: $out"
out=$(write task t1 --package arm 2>&1) && fail 'write: a made-by role is refused'
[[ $out == *'made by `ws task new`'* && ! -e $w/tasks ]] || fail "write names the command of a made-by role: $out"
out=$(run $with env WS_TARGET="$w" "${document[@]}" roles task 2>&1) && fail 'roles <role>: a made-by role exits 1'
[[ $out == *'made by: ws task new'* ]] || fail "roles <role> shows made-by: $out"
[[ $(run $with env WS_TARGET="$w" "${document[@]}" roles 2>&1) =~ task\ +task\ +made-by ]] ||
  fail 'roles lists a made-by role as made-by'
write issue slow-grip --package arm >/dev/null && write issue loose-grip --package arm >/dev/null
[[ -f $w/issues/arm/0001-slow-grip.md && -f $w/issues/arm/0002-loose-grip.md ]] ||
  fail "write: issues numbered in turn: $(ls "$w/issues/arm" 2>&1)"
run $without env WS_TARGET="$w" "${document[@]}" write issue x --package arm >/dev/null 2>&1 && fail 'write without mdquill is refused'

# The table of documents: each written document's row in the workspace's own scope, the trackable one under its
# final name; mv takes a row along.
rows=$w/.ws/mdquill/documents.tsv
grep -qxF "check	$r/report-reach.trailer.md" "$rows" && grep -qxF "issue	$w/issues/arm/0001-slow-grip.md" "$rows" ||
  fail "write adds each row to the workspace's table: $(cat "$rows" 2>&1)"
run $with "${document[@]}" mv "$w/issues/arm/0001-slow-grip.md" "$w/archived/issues/arm/" >/dev/null ||
  fail 'mv a document with a row'
grep -qxF "issue	$w/archived/issues/arm/0001-slow-grip.md" "$rows" && ! grep -qF '	'"$w/issues/arm/0001" "$rows" ||
  fail "mv takes the row along: $(cat "$rows")"
run $with "${document[@]}" mv "$w/issues/arm/0002-loose-grip.md" "$w/archived/issues/arm/" >/dev/null &&
  write issue worn-grip --package arm >/dev/null && [[ -f $w/issues/arm/0003-worn-grip.md ]] ||
  fail "write: a number archived from the folder is not given again: $(ls "$w/issues/arm" 2>&1)"

((status)) || echo "   mv, lint through mdtrailer cat, the setup and its guards, write (roles, templates, kinds, made-by), the table checked"
exit $status
