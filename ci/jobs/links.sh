#!/usr/bin/env bash
# The instance's links (lib/ws/lib/links.py, run by ws housekeeping) on a scratch instance (never a real one), holding
# a workspace with no group and two of a group: with no [link] section it makes no links; with the instance template's
# sections, --check reports the missing links and changes nothing; a run makes the document, report and metrics links
# at each workspace's path, relative, only where the target exists, skips a section it cannot apply, links each
# workspace's ci/ beside the instance's own jobs/ (a workspace at the path jobs, or below triggers while the instance
# has no triggers yet, is reported and gets no link), reports a real folder in the way and leaves it as it is; a second run finds nothing to do; a workspace's own
# run writes nothing and says the root is behind. A topic's packages: list is checked both ways against the packages'
# report indexes (no rule asked for), and its folder is written into the other workspace's additionalDirectories, the
# user's own entries kept.
set -uo pipefail
ws=$WS_TOOL/bin/ws
[[ -f $WS_TOOL/lib/ws/lib/links.py ]] || { echo "   missing $WS_TOOL/lib/ws/lib/links.py"; exit 1; }
status=0
fail() { echo "   FAIL: $*"; status=1; }
sandbox=$(mktemp -d)
trap 'rm -rf "$sandbox"' EXIT
unset WS_TARGET WS_ACTIVE CLAUDE_PROJECT_DIR
home=$sandbox/ws
workspace() {  # workspace <name> <path> [<group>]
  mkdir -p "$home/$2/.ws"
  git config -f "$home/$2/.ws/config" workspace.name "$1"
  git config -f "$home/$2/.ws/config" workspace.kind packages
  [[ -n ${3:-} ]] && git config -f "$home/$2/.ws/config" workspace.group "$3"
  git config -f "$home/.ws/config" "workspace.$1.path" "$2"
}
mkdir -p "$home/.ws"
git config -f "$home/.ws/config" workspace.name lab
git config -f "$home/.ws/config" workspace.kind instance
workspace tools tools
workspace robots robots/robots robots
workspace robots-sim robots/robots-sim robots
workspace jobs jobs
workspace triggers-sub triggers/sub
mkdir -p "$home"/tools/{plans,issues,metrics,ci,repports/renderer} "$home/jobs/ci" "$home/triggers/sub/ci" "$home/ci/jobs" \
  "$home"/robots/robots/plans \
  "$home"/robots/robots-sim/{plans,scratchpads,repports/arm-run} "$home/metrics/raw"
touch "$home/ci/jobs/mine.sh"   # the instance's own job
touch "$home/tools/repports/README.md"
mkdir -p "$home/prs/tools"   # a real folder where a link goes: reported, left alone
touch "$home/prs/tools/mine.md"
mkdir -p "$home/tools/prs"
# ws.lib.links reports its own crash as a problem: every run's output is checked for it, so a negative grep cannot
# pass on a crash
hk() {
  local out code
  out=$(env -i HOME="$sandbox" PATH=/usr/bin:/bin WS_HOME="$home" "$ws" -C "$1" housekeeping --no-gh "${@:2}" 2>&1)
  code=$?
  grep 'lib/ws/lib/links.py \(stopped\|failed\)' <<<"$out" >>"$sandbox/crashes"
  printf '%s\n' "$out"
  return $code
}
snapshot() { (cd "$sandbox" && find . -printf '%p %l\n' | sort; cat "$home"/*/.claude/settings.local.json 2>/dev/null); }

# no [link] section: no links
out=$(hk "$home")
grep -q 'no \[link "<name>"\] section' <<<"$out" || fail "no section is said ($out)"
[[ -e $home/plans/tools ]] && fail 'a link made with no [link] section'
# the instance template's sections, and one that cannot be applied
git config -f "$WS_TOOL/templates/instance/.ws/config.template" --get-regexp '^link\.' |
  while read -r key value; do git config -f "$home/.ws/config" --add "$key" "$value"; done
git config -f "$home/.ws/config" link.outside.at 'docs/<ws path>'
git config -f "$home/.ws/config" link.outside.to '../<ws path>/docs'
git config -f "$home/.ws/config" link.outside.each workspace
before=$(snapshot)
out=$(hk "$home" --check); code=$?
[[ $code == 1 ]] || fail "--check exits 1 on missing links (got $code)"
grep -q 'plans/robots/robots-sim: missing' <<<"$out" || fail "--check: a group's workspace link ($out)"
[[ $(snapshot) == "$before" ]] || fail '--check changed files'
out=$(hk "$home/robots/robots-sim" --check)
grep -q "the root's links are out of date" <<<"$out" || fail "a workspace's run says the root is behind ($out)"
[[ $(snapshot) == "$before" ]] || fail "a workspace's run changed files"
out=$(hk "$home/tools" --check)
grep -q "the root's links: prs/tools: a folder" <<<"$out" || fail "a workspace's run says what is in the way ($out)"

out=$(hk "$home")
expect() {  # expect <link> <target>
  [[ -L $home/$1 && $(readlink "$home/$1") == "$2" ]] || fail "$1 -> $2 (got $(readlink "$home/$1" 2>&1))"
}
expect plans/tools ../tools/plans
expect plans/robots/robots ../../robots/robots/plans
expect plans/robots/robots-sim ../../robots/robots-sim/plans
expect issues/tools ../tools/issues
expect scratchpads/robots/robots-sim ../../robots/robots-sim/scratchpads
expect experiments/tools.renderer ../tools/repports/renderer
expect experiments/robots-sim.arm-run ../robots/robots-sim/repports/arm-run
expect metrics/tools ../tools/metrics
expect ci/tools ../tools/ci
[[ -d $home/plans/robots && ! -L $home/plans/robots ]] || fail "a group's folder is a plain folder"
[[ -e $home/issues/robots ]] && fail 'a link only where its target exists (robots has no issues/)'
[[ -e $home/experiments/tools.README.md ]] && fail 'only report folders are linked'
[[ -d $home/prs/tools && ! -L $home/prs/tools && -f $home/prs/tools/mine.md ]] || fail 'the folder in the way was touched'
grep -q 'prs/tools: a folder, not the link' <<<"$out" || fail "the folder in the way is reported ($out)"
grep -q "ci/jobs: ci/jobs is the instance's own" <<<"$out" || fail "a workspace at jobs is reported ($out)"
[[ -f $home/ci/jobs/mine.sh && ! -L $home/ci/jobs ]] || fail "the instance's own ci/jobs was touched"
grep -q "ci/triggers/sub: ci/triggers is the instance's own" <<<"$out" ||
  fail "a workspace below triggers is reported, the instance having none yet ($out)"
[[ -e $home/ci/triggers ]] && fail 'a link made where the instance keeps its triggers'
[[ -e $home/ci/robots ]] && fail 'a ci/ link only where the workspace has a ci/'

grep -q '\[link "outside"\]: .*skipped' <<<"$out" || fail "a section that leaves the instance is skipped ($out)"
[[ -e $home/docs ]] && fail 'a skipped section made something'
git config -f "$home/.ws/config" --remove-section link.outside
git config -f "$home/.ws/config" --remove-section workspace.jobs && rm -r "$home/jobs"
git config -f "$home/.ws/config" --remove-section workspace.triggers-sub && rm -r "$home/triggers"
[[ -d $home/metrics/raw ]] || fail "the instance's own metrics stay"

rm -r "$home/prs/tools"
hk "$home" >/dev/null
expect prs/tools ../tools/prs
before=$(snapshot)
out=$(hk "$home" --check) || fail "--check of a kept instance exits 0 ($out)"
out=$(hk "$home/robots/robots-sim" --check) || fail "--check of a kept workspace exits 0 ($out)"
grep -q "links to this workspace are up to date" <<<"$out" || fail "a kept workspace's run says so ($out)"
[[ $(snapshot) == "$before" ]] || fail 'a second run changed files'

# a report gone: its link is reported, never removed
rm -r "$home/tools/repports/renderer"
out=$(hk "$home" --check)
grep -q 'experiments/tools.renderer -> .*remove it by hand' <<<"$out" || fail "a link to a report gone ($out)"
hk "$home" >/dev/null
[[ -L $home/experiments/tools.renderer ]] || fail 'a stale link was removed'
rm "$home/experiments/tools.renderer"

# a topic: robots-sim's arm-run lists a package of tools; each package's report index links it, the user's entry stays
printf -- '---\npackages: [robots-sim/arm, tools/renderer, tools/ghost]\n---\n# Arm run\n' >"$home/robots/robots-sim/repports/arm-run/README.md"
mkdir -p "$home/tools/.claude" "$home/tools/repports/renderer" "$home/robots/robots-sim/repports/arm"
printf '{"permissions": {"additionalDirectories": ["/opt/mine"]}}\n' >"$home/tools/.claude/settings.local.json"
out=$(hk "$home" --check)
grep -q 'packages: tools/renderer: tools/repports/README.md does not link it' <<<"$out" ||
  fail "a package whose report indexes do not link the report ($out)"
grep -q "packages: tools/ghost: no package 'ghost'" <<<"$out" || fail "a package that does not exist ($out)"
grep -q 'additionalDirectories to update' <<<"$out" || fail "--check: the folder for the other workspace ($out)"
printf -- '---\npackages: [robots-sim/arm, tools/renderer]\n---\n# Arm run\n' >"$home/robots/robots-sim/repports/arm-run/README.md"
printf '# renderer reports\n\n- [the arm run](../../../robots/robots-sim/repports/arm-run/README.md)\n' \
  >"$home/tools/repports/renderer/README.md"
printf '# arm reports\n\n- [the run](../arm-run/)\n' >"$home/robots/robots-sim/repports/arm/README.md"
mkdir -p "$home/robots/robots-sim/repports/hand" "$home/robots/robots-sim/repports/survey" "$home/robots/robots-sim/.claude/rules"
printf '# hand\n' >"$home/robots/robots-sim/.claude/rules/hand.md"
printf '# hand reports\n\n- [the run](../arm-run/README.md "The arm run")\n' >"$home/robots/robots-sim/repports/hand/README.md"
printf '# A survey\n\nSee also [the arm run](../arm-run/).\n' >"$home/robots/robots-sim/repports/survey/README.md"
out=$(hk "$home")
grep -q 'hand/README.md links .*arm-run, whose packages: does not list robots-sim/hand' <<<"$out" ||
  fail "a package's index linking a topic that does not list it, the link with a title ($out)"
grep -q 'survey/README.md links' <<<"$out" && fail "a report that is no package's index links a topic ($out)"
rm -r "$home/robots/robots-sim/repports/hand" "$home/robots/robots-sim/repports/survey" "$home/robots/robots-sim/.claude/rules" \
  "$home/experiments/robots-sim.hand" "$home/experiments/robots-sim.survey"
dirs=$(python3 -c 'import json,sys; print(" ".join(json.load(open(sys.argv[1]))["permissions"]["additionalDirectories"]))' \
  "$home/tools/.claude/settings.local.json")
[[ $dirs == "/opt/mine $(readlink -f "$home/robots/robots-sim/repports/arm-run")" ]] || fail "additionalDirectories ($dirs)"
[[ -e $home/robots/robots-sim/.claude/settings.local.json ]] && fail "the report's own workspace gets no entry"
[[ -e $home/tools/.claude/rules ]] && fail 'a rule was asked for'
out=$(hk "$home" --check) || fail "--check with the topic linked both ways, no rule, exits 0 ($out)"
grep -q '1 report(s) list packages, each linked both ways' <<<"$out" || fail "the topic is counted ($out)"
# the topic drops the package: its folder stays in the other workspace's settings (it may be the user's), said
printf -- '---\npackages: [robots-sim/arm]\n---\n# Arm run\n' >"$home/robots/robots-sim/repports/arm-run/README.md"
printf '# renderer reports\n' >"$home/tools/repports/renderer/README.md"
out=$(hk "$home")
grep -q "additionalDirectories lists .*arm-run, which no report's packages: asks for" <<<"$out" ||
  fail "an entry no report asks for is said ($out)"
dirs=$(python3 -c 'import json,sys; print(len(json.load(open(sys.argv[1]))["permissions"]["additionalDirectories"]))' \
  "$home/tools/.claude/settings.local.json")
[[ $dirs == 2 ]] || fail "an entry no report asks for is kept ($dirs)"

# a package with no report index of its own: its workspace's index, repports/README.md, links the report
git config -f "$home/tools/.ws/manifest" package.draw.path src/draw
printf -- '---\npackages: [robots-sim/arm, tools/draw]\n---\n# Arm run\n' >"$home/robots/robots-sim/repports/arm-run/README.md"
mv "$home/tools/repports/README.md" "$home/tools/repports/README.md.kept"
out=$(hk "$home" --check)
grep -q 'packages: tools/draw: no report index tools/repports/draw/README.md or tools/repports/README.md' <<<"$out" ||
  fail "a package with neither report index ($out)"
printf '# tools reports\n' >"$home/tools/repports/README.md"
out=$(hk "$home" --check)
grep -q 'packages: tools/draw: tools/repports/README.md does not link it' <<<"$out" ||
  fail "a workspace's report index that does not link the report ($out)"
printf '# tools reports\n\n- [the arm run](../../robots/robots-sim/repports/arm-run/)\n' >"$home/tools/repports/README.md"
out=$(hk "$home" --check)
grep -q 'packages: tools/draw' <<<"$out" && fail "the workspace's report index links the report ($out)"
grep -q 'each linked both ways' <<<"$out" || fail "the workspace's report index: the step ends clean ($out)"
grep -q 'tools/repports/README.md links' <<<"$out" && fail "the workspace's report index is no package's ($out)"
mv "$home/tools/repports/README.md.kept" "$home/tools/repports/README.md"
printf -- '---\npackages: [robots-sim/arm]\n---\n# Arm run\n' >"$home/robots/robots-sim/repports/arm-run/README.md"

# the frontmatter's other forms: one package without a list, a comment, CRLF; a name with _ for a folder with -
git config -f "$home/tools/.ws/manifest" package.my_pkg.path src/my_pkg
mkdir -p "$home/tools/repports/my-pkg"
printf '# my-pkg reports\n\n- [the arm run](<../../../robots/robots-sim/repports/arm-run/>)\n' >"$home/tools/repports/my-pkg/README.md"
printf -- '---\r\npackages: tools/my_pkg  # the scalar form\r\n---\r\n# Arm run\r\n' >"$home/robots/robots-sim/repports/arm-run/README.md"
out=$(hk "$home" --check)
grep -q 'each linked both ways' <<<"$out" || fail "a scalar packages:, a comment, CRLF, my_pkg in my-pkg/ ($out)"
printf -- '---\npackages: tools/ghost\n---\n# Arm run\n' >"$home/robots/robots-sim/repports/arm-run/README.md"
out=$(hk "$home" --check)
grep -q "packages: tools/ghost: no package 'ghost'" <<<"$out" || fail "a scalar packages: is read ($out)"
rm -rf "$home/tools/repports/my-pkg" "$home/experiments/tools.my-pkg"

# a package of the instance need only exist: the instance keeps no report index
mkdir -p "$home/.claude/rules" && printf '# session-eval\n' >"$home/.claude/rules/session-eval.md"
printf -- '---\npackages: [robots-sim/arm, lab/session-eval]\n---\n# Arm run\n' >"$home/robots/robots-sim/repports/arm-run/README.md"
out=$(hk "$home" --check)
grep -q 'packages: lab/session-eval' <<<"$out" && fail "a package of the instance asked for a report index ($out)"
rm "$home/.claude/rules/session-eval.md"
printf -- '---\npackages: [robots-sim/arm]\n---\n# Arm run\n' >"$home/robots/robots-sim/repports/arm-run/README.md"

# a report is never its own index: renderer's own README lists tools/renderer and links only its results
mkdir -p "$home/tools/repports/renderer/results"
cp "$home/tools/repports/renderer/README.md" "$home/tools/repports/renderer/README.md.kept"
printf -- '---\npackages: [renderer, robots-sim/arm]\n---\n# Renderer\n\n- [results](results/summary.md)\n' \
  >"$home/tools/repports/renderer/README.md"
out=$(hk "$home" --check)
grep -q 'repports/renderer: packages: tools/renderer: tools/repports/README.md does not link it' <<<"$out" ||
  fail "a report taken for its own index ($out)"
mv "$home/tools/repports/renderer/README.md.kept" "$home/tools/repports/renderer/README.md"
rmdir "$home/tools/repports/renderer/results"

# a report two levels down, listing a bare package of its own workspace; the settings file a link, its mode kept
mkdir -p "$home/robots/robots/repports/hand/grip" "$home/tools/.claude/real"
printf -- '---\npackages: [hand, tools/renderer]\n---\n# Grip\n' >"$home/robots/robots/repports/hand/grip/README.md"
printf '# hand reports\n\n- [grip](grip/README.md)\n' >"$home/robots/robots/repports/hand/README.md"
printf '# renderer reports\n\n- [grip](../../../robots/robots/repports/hand/grip/)\n' >"$home/tools/repports/renderer/README.md"
mv "$home/tools/.claude/settings.local.json" "$home/tools/.claude/real/settings.json"
chmod 644 "$home/tools/.claude/real/settings.json"
ln -s real/settings.json "$home/tools/.claude/settings.local.json"
out=$(hk "$home")
grep -q "packages: tools/renderer" <<<"$out" && fail "a report two levels down, linked both ways ($out)"
grep -q 'hand/grip.*packages: robots/hand' <<<"$out" && fail "a bare package is the report's own workspace's ($out)"
[[ -L $home/tools/.claude/settings.local.json ]] || fail 'the settings file stays a link'
grep -q 'hand/grip' "$home/tools/.claude/real/settings.json" || fail 'the report two levels down opened to tools'
[[ $(stat -c %a "$home/tools/.claude/real/settings.json") == 644 ]] || fail 'the settings file keeps its mode'

# a settings file of the wrong shape: said, left as it is, the step goes on
mkdir -p "$home/robots/robots-sim/.claude"
printf '{"permissions": null}\n' >"$home/robots/robots-sim/.claude/settings.local.json"
printf -- '---\npackages: [robots-sim/arm, robots/hand]\n---\n# Arm run\n' >"$home/robots/robots-sim/repports/arm-run/README.md"
out=$(hk "$home"); code=$?
grep -q 'settings.local.json: unreadable (permissions is not an object)' <<<"$out" || fail "a malformed settings file ($out)"
grep -q 'links.py' <<<"$out" && fail "the step stopped on a malformed settings file ($out)"
[[ $(cat "$home/robots/robots-sim/.claude/settings.local.json") == '{"permissions": null}' ]] || fail 'the malformed file was changed'
rm "$home/robots/robots-sim/.claude/settings.local.json"

# a link in another form to the right target is up to date; the user's own broken link is not ours
rm "$home/plans/tools" && ln -s "$home/tools/plans" "$home/plans/tools"
ln -s /nowhere "$home/plans/mine"
out=$(hk "$home" --check)
grep -q 'plans/tools' <<<"$out" && fail "an absolute link to the right target ($out)"
grep -q 'plans/mine' <<<"$out" && fail "the user's own link judged ($out)"
rm "$home/plans/mine"

# bad workspace paths and sections are skipped; a name with a space works; an instance off WS_HOME is an instance
git config -f "$home/.ws/config" workspace.out.path ../outside
git config -f "$home/.ws/config" link.all.at plans/all && git config -f "$home/.ws/config" link.all.to '<ws path>/plans'
git config -f "$home/.ws/config" link.all.each workspace
git config -f "$home/.ws/config" link.self.at '<ws path>/plans/self' && git config -f "$home/.ws/config" link.self.to '<ws path>/plans'
git config -f "$home/.ws/config" link.self.each workspace
workspace 'my tools' 'my tools'
mkdir -p "$home/my tools/plans" "$sandbox/outside/plans"
out=$(env -i HOME="$sandbox" PATH=/usr/bin:/bin WS_HOME="$sandbox/elsewhere" "$ws" -C "$home" housekeeping --no-gh 2>&1)
grep -q 'path = ../outside: .*skipped' <<<"$out" || fail "a workspace path out of the instance is skipped ($out)"
[[ -e $home/outside || -L $home/outside || -L $home/plans/../outside ]] && fail 'a link made from a path out of the instance'
grep -q '\[link "all"\]: .*names the workspace' <<<"$out" || fail "a section with no workspace in at ($out)"
grep -q '\[link "self"\]: .*not inside a workspace' <<<"$out" || fail "a section inside a workspace ($out)"
[[ -e $home/plans/all || -e $home/tools/plans/self ]] && fail 'a skipped section made a link'
expect "plans/my tools" "../my tools/plans"
[[ -s $sandbox/crashes ]] && fail "links.py stopped: $(cat "$sandbox/crashes")"
exit $status
