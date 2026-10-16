#!/usr/bin/env bash
# ws document, in a sandbox WS_HOME with a workspace and the instance: mv moves a folder and a file with every link to
# it rewritten (relative, reference, home-relative), leaves code and the packages alone, keeps the moved file's own
# links, moves with git mv, and to <name>.trailer.md runs mdtrack init (refused without mdtrack); the git setup that
# `ws setup` runs sets the merge and diff drivers once; lint-markdown reads a trackable file through mdtrailer cat.
# mdtrack and mdtrailer are small fakes here, so the checks need neither installed.
set -uo pipefail
status=0
fail() { echo "   FAIL: $*"; status=1; }
document=$WS_TOOL/lib/ws/ws-document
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
chmod +x "$tools/mdtrack" "$tools/mdtrailer"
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
out=$(run $without "$document" mv -n "$w/repports/arm/grip" "$w/experiments/arm/")
[[ $out == *'would move'*'links: ~/ws/robots-sim/plans/arm/plan.md'* && -d $w/repports/arm/grip ]] ||
  fail "mv -n lists the changes and changes nothing: $out"
run $without "$document" mv "$w/repports/arm/grip" "$w/experiments/arm/" >/dev/null || fail 'mv a folder'
plan=$(cat "$w/plans/arm/plan.md")
[[ $plan == *'(../../experiments/arm/grip/README.md#runs)'* && $plan == *'(../../experiments/arm/grip/)'* &&
  $plan == *'[g]: ../../experiments/arm/grip/run.sh'* ]] || fail "mv rewrites inline, folder and reference links: $plan"
[[ $plan == *'`[code](../../repports/arm/grip/README.md)`'* ]] || fail 'mv leaves links in code alone'
grep -q 'repports' "$w/src/arm/README.md" || fail 'mv leaves the packages alone'
grep -q '(~/ws/robots-sim/experiments/arm/grip/run.sh)' "$home/ws/whiteboards/todo.md" ||
  fail "mv rewrites the instance's links, ~/ form kept: $(cat "$home/ws/whiteboards/todo.md")"
[[ $(git -C "$w" status --short) == *'R  repports/arm/grip/run.sh -> experiments/arm/grip/run.sh'* ]] ||
  fail "mv uses git mv for tracked files: $(git -C "$w" status --short)"

# A file to a trackable file in a new folder: its own links follow, mdtrack init runs.
out=$(run $without "$document" mv "$w/plans/arm/plan.md" "$w/plans/arm/plan/plan.trailer.md" 2>&1) &&
  fail 'mv to a .trailer.md without mdtrack is refused'
[[ $out == *'uv tool install'* && -f $w/plans/arm/plan.md ]] || fail "the refusal names the install and moves nothing: $out"
run $with "$document" mv "$w/plans/arm/plan.md" "$w/plans/arm/plan/plan.trailer.md" >/dev/null || fail 'mv to a .trailer.md'
new=$w/plans/arm/plan/plan.trailer.md
[[ -f $new ]] && grep -q '^<!-- trailer v1$' "$new" || fail 'mv runs mdtrack init'
grep -q '(../../../experiments/arm/grip/README.md#runs)' "$new" || fail "mv keeps the moved file's own links: $(cat "$new")"
grep -q '(../../../plans/arm/plan/plan.trailer.md)' "$w/experiments/arm/grip/README.md" ||
  fail "mv points links at the trackable file: $(cat "$w/experiments/arm/grip/README.md")"
run $with "$document" mv "$w/experiments/arm/grip/run.sh" "$new" 2>/dev/null && fail 'mv onto an existing file is refused'

# lint-markdown reads the document alone; without the tools a trackable file is a problem.
printf '# Doc\n\n<!-- trailer v1\n# history\n## first version\n-->\n' >"$sandbox/doc.trailer.md"
out=$(run $with python3 "$linter" "$sandbox/doc.trailer.md" "$new")
[[ $out == *'2 file(s), 0 problem(s)'* ]] || fail "lint-markdown through mdtrailer cat: $out"
out=$(run $without python3 "$linter" "$sandbox/doc.trailer.md")
[[ $out == *'neither mdtrailer nor mdtrack'*'1 problem(s)'* ]] || fail "lint-markdown without the tools: $out"

# The git setup ws setup runs: the repositories holding a trackable file, packages excluded, once.
git -C "$w/src/arm" init -q && cp "$sandbox/doc.trailer.md" "$w/src/arm/"
out=$(run $with "$document" --setup-git)
[[ $out == *'set ~/ws/robots-sim: merge driver, diff driver (mdtrailer cat)'* && $out != *src/arm* ]] ||
  fail "the git setup sets the workspace's repository, not the package's: $out"
[[ $(git -C "$w" config diff.mdtrailer.textconv) == 'mdtrailer cat' && -n $(git -C "$w" config merge.mdtrack.driver) ]] &&
  grep -qx '\*.trailer.md diff=mdtrailer' "$w/.gitattributes" && grep -qx '\*.trailer.md merge=mdtrack' "$w/.gitattributes" ||
  fail 'the git setup writes both drivers and both attributes'
[[ -z $(run $with "$document" --setup-git) ]] || fail 'the git setup a second time changes nothing'
[[ $(run $without "$document" --setup-git) == *'note: mdtrack is not installed'* ]] || fail 'the git setup without the tools says so'

((status)) || echo "   mv (folder, file to trackable, refusals), lint through mdtrailer cat, the git setup checked"
exit $status
