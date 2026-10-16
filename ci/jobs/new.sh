#!/usr/bin/env bash
# `ws new`: creates a workspace of each kind from the built-in template workspace/ (this package's, copied into a
# temporary data folder as ws setup installs it, with an empty instance) into a temporary folder (no plugins, no
# bootstrap), with the kind's files only (.ws/config and .ws/manifest, no .ws.conf), every placeholder filled, no
# file overwritten on a second run, the bootstrap commands printed, and the allow rules (ws_allow_rules) written; ws
# setup adds them to existing workspaces once. Kind packages: no env.sh, no COLCON_IGNORE,
# the template's folders still made, no bootstrap and no --buildconf needed.
set -uo pipefail
ws=$WS_TOOL/bin/ws
status=0
fail() { echo "   FAIL: $*"; status=1; }
[[ -x $WS_TOOL/lib/ws/ws-new ]] || { echo "   missing $WS_TOOL/lib/ws/ws-new (or not executable)"; exit 1; }
[[ -d $WS_TOOL/templates/workspace ]] || { echo "   missing $WS_TOOL/templates/workspace"; exit 1; }
sandbox=$(mktemp -d)
unset WS_TARGET WS_ACTIVE CLAUDE_PROJECT_DIR
trap 'rm -rf "$sandbox"' EXIT
export WS_HOME=$sandbox/home WS_DATA=$sandbox/data
mkdir -p "$WS_HOME" "$WS_DATA"
cp -a "$WS_TOOL/templates" "$WS_DATA/templates"   # what ws setup installs (job templates checks the install itself)

common=(README.md CLAUDE.md .ws/config .ws/manifest .claude/README.md .claude/rules/README.md .claude/handoffs/README.md
  .claude/sessions.json docs/adr/README.md)
colcon=(docs plans issues prs repports scratchpads archived packages)
for kind in autoproj unreal-dev packages; do
  dir=$sandbox/$kind
  out=$("$ws" new test/t-$kind --kind $kind --buildconf https://example.com/org/the_conf.git --branch b1 \
    --path "$dir" --no-plugins --no-bootstrap 2>&1) || { fail "ws new ($kind): $out"; continue; }
  for file in "${common[@]}"; do [[ -f $dir/$file ]] || fail "$kind: no $file"; done
  for folder in "${colcon[@]}"; do
    [[ -d $dir/$folder ]] || fail "$kind: no $folder/"
    if [[ $kind == packages ]]; then [[ -e $dir/$folder/COLCON_IGNORE ]] && fail "packages: $folder/COLCON_IGNORE"
    else [[ -f $dir/$folder/COLCON_IGNORE ]] || fail "$kind: no $folder/COLCON_IGNORE"; fi
  done
  if [[ $kind == unreal-dev ]]; then
    [[ -f $dir/env.sh ]] || fail 'unreal-dev: no env.sh'
    [[ $(bash -c ". '$dir/env.sh'; echo \$WS_ROOT") == "$dir" ]] || fail 'unreal-dev: env.sh exports WS_ROOT'
  else
    [[ -e $dir/env.sh ]] && fail "$kind: env.sh written"
  fi
  python3 -c 'import json, sys; assert "Bash(ws claude:*)" in json.load(open(sys.argv[1]))["permissions"]["allow"]' \
    "$dir/.claude/settings.json" 2>/dev/null || fail "$kind: .claude/settings.json does not allow Bash(ws claude:*)"
  [[ -e $dir/.ws/config.template ]] && fail "$kind: .ws/config.template copied as is"
  [[ -e $dir/.ws.conf ]] && fail "$kind: a legacy .ws.conf written"
  grep -rln '{{' "$dir" | sed 's/^/   FAIL: placeholder or marker left in /' | grep . && status=1
  [[ $(git config -f "$dir/.ws/config" workspace.name) == "t-$kind" &&
    $(git config -f "$dir/.ws/config" workspace.kind) == "$kind" &&
    $(git config -f "$dir/.ws/config" workspace.group) == test ]] || fail "$kind: .ws/config (name, kind, group)"
  git config -f "$dir/.ws/manifest" --list >/dev/null 2>&1 || fail "$kind: .ws/manifest parses"
  [[ -z $(git config -f "$dir/.ws/manifest" --list 2>/dev/null) ]] || fail "$kind: .ws/manifest is not empty"
  [[ $(env -i HOME="$sandbox" PATH=/usr/bin:/bin "$ws" -C "$dir" config workspace.name 2>/dev/null) == "t-$kind" ]] ||
    fail "$kind: ws -C <new workspace> config workspace.name"
  [[ $kind == packages ]] || grep -q 'https://example.com/org/the_conf.git' "$dir/README.md" ||
    fail "$kind: README names the buildconf"
  grep -q "ws activate t-$kind" "$dir/README.md" || fail "$kind: README says how to activate"
  grep -qE 'ws (update|test|lint|mermaid|packages|enter|init|root|cd) ' "$dir/README.md" "$dir/CLAUDE.md" && fail "$kind: a removed ws command in README.md or CLAUDE.md"
  ws_file=$dir/t-$kind.code-workspace
  python3 -c 'import json, sys; json.load(open(sys.argv[1]))' "$ws_file" 2>/dev/null || fail "$kind: t-$kind.code-workspace is valid JSON"
  grep -q '"args": \["activate", "t-'"$kind"'"\]' "$ws_file" || fail "$kind: code-workspace terminal profile runs ws activate"
  ls "$dir"/*@* >/dev/null 2>&1 && fail "$kind: a @<kind> file copied as is"
  grep -q '"path": "packages"' "$ws_file" || fail "$kind: code-workspace root on packages/"
  case $kind in
    autoproj) grep -q 'autoproj:build' "$dir/CLAUDE.md" || fail 'autoproj: CLAUDE.md names the autoproj skills'
      grep -q 'unreal-dev' "$dir/README.md" && fail 'autoproj: README has unreal-dev text' ;;
    unreal-dev) grep -q 'autoproj' "$dir/CLAUDE.md" "$dir/README.md" && fail 'unreal-dev: autoproj text left'
      grep -q 'the_conf/bootstrap.sh' "$dir/README.md" || fail 'unreal-dev: README bootstrap with the buildconf dir' ;;
    packages) grep -qiE 'autoproj|unreal|the_conf|amake|colcon' "$dir/README.md" "$dir/CLAUDE.md" &&
        fail "packages: autoproj, unreal-dev, buildconf or colcon text left"
      grep -q 'builds on its own' "$dir/README.md" && grep -q 'builds on its own' "$dir/CLAUDE.md" ||
        fail 'packages: README.md and CLAUDE.md say each package builds on its own' ;;
  esac
  echo changed >"$dir/README.md"
  out=$("$ws" new test/t-$kind --kind $kind --path "$dir" --no-plugins --no-bootstrap 2>&1)
  grep -q 'skip   README.md' <<<"$out" && [[ $(cat "$dir/README.md") == changed ]] || fail "$kind: second run overwrote"
done
out=$("$ws" new test/t --kind unreal-dev --buildconf https://example.com/x.git --branch b2 --path "$sandbox/boot" \
  --no-plugins 2>&1)
grep -q 'git clone -b b2 https://example.com/x.git' <<<"$out" && grep -q 'UNREAL_ENGINE_DIR=/opt/UnrealEngine/current' <<<"$out" ||
  fail 'unreal-dev bootstrap commands'
out=$("$ws" new test/t --kind autoproj --buildconf https://example.com/y.git --path "$sandbox/boot2" --no-plugins 2>&1)
grep -q 'autoproj_bootstrap git https://example.com/y.git branch=main' <<<"$out" || fail 'autoproj bootstrap commands'
out=$("$ws" new test/t --kind packages --path "$sandbox/boot3" --no-plugins 2>&1) || fail "packages without --buildconf: $out"
grep -q 'Nothing to bootstrap' <<<"$out" && ! grep -qE 'git clone|autoproj_bootstrap' <<<"$out" ||
  fail "packages: no bootstrap commands ($out)"
"$ws" new test/t --kind other --path "$sandbox/bad" --no-plugins >/dev/null 2>&1 && fail 'unknown kind accepted'
"$ws" new test/t --kind autoproj --path "$sandbox/dry" --no-plugins --no-bootstrap --dry-run >/dev/null 2>&1
[[ -e $sandbox/dry ]] && fail '--dry-run wrote files'
# ws setup adds the allow rules to each workspace it finds, once, keeping the rules already there.
h=$sandbox/h ws1=$WS_HOME/g/one ws2=$WS_HOME/two
mkdir -p "$h" "$ws1/.ws" "$ws2/.ws" "$ws2/.claude"
git config -f "$ws1/.ws/config" workspace.name one && git config -f "$ws2/.ws/config" workspace.name two
printf '{\n  "permissions": {\n    "allow": [\n      "Bash(make:*)"\n    ]\n  }\n}\n' >"$ws2/.claude/settings.json"
setup() { env -u XDG_DATA_HOME -u XDG_BIN_HOME -u XDG_STATE_HOME -u BASH_COMPLETION_USER_DIR HOME="$h" \
  "$ws" setup 2>&1; }
out=$(setup) || fail "ws setup: $out"
grep -q "add .*g/one/.claude/settings.json" <<<"$out" && grep -q "add .*two/.claude/settings.json" <<<"$out" ||
  fail "ws setup does not add the allow rules to each workspace ($out)"
allow=$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))["permissions"]["allow"])' \
  "$ws2/.claude/settings.json")
[[ $allow == "['Bash(make:*)', 'Bash(ws claude:*)']" ]] || fail "ws setup drops the rules already there ($allow)"
out=$(setup)
grep -q 'add ' <<<"$out" && fail "a second ws setup adds the rules again ($out)"
((status)) || echo '   ws new: the kinds, placeholders, no overwrite, bootstrap commands, dry run, allow rules checked'
exit $status
