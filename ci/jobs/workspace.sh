#!/usr/bin/env bash
# `ws workspace new`: creates a workspace of each kind from the built-in template workspace/ (this package's, copied
# into a temporary data folder as ws bootstrap installs it) into a temporary instance (no plugins), with the kind's
# files only (.ws/config and .ws/manifest, no .ws.conf), every placeholder filled, no file overwritten on a second
# run, a git repository whose .gitignore tracks the workspace-only files, [source] for --source, and the workspace
# listed in the instance, the allow rules written (ws_allow_rules). Kind packages: no env.sh, no COLCON_IGNORE, the template's folders still made. Also: names
# and groups checked, a name the instance knows refused, --kind instance from the template instance/.
set -uo pipefail
ws=$WS_TOOL/bin/ws
status=0
fail() { echo "   FAIL: $*"; status=1; }
[[ -x $WS_TOOL/lib/ws/ws-workspace ]] || { echo "   missing $WS_TOOL/lib/ws/ws-workspace (or not executable)"; exit 1; }
[[ -d $WS_TOOL/templates/workspace ]] || { echo "   missing $WS_TOOL/templates/workspace"; exit 1; }
sandbox=$(mktemp -d)
unset WS_TARGET WS_ACTIVE CLAUDE_PROJECT_DIR
trap 'rm -rf "$sandbox"' EXIT
export WS_HOME=$sandbox/home WS_DATA=$sandbox/data
mkdir -p "$WS_HOME" "$WS_DATA"
cp -a "$WS_TOOL/templates" "$WS_DATA/templates"   # what ws bootstrap installs (job templates checks the install)
export GIT_CONFIG_GLOBAL=$sandbox/gitconfig
git config --global user.name ci && git config --global user.email ci@example.com
"$ws" workspace new inst --kind instance >/dev/null 2>&1 || fail 'ws workspace new --kind instance'
[[ $(git config -f "$WS_HOME/.ws/config" workspace.kind) == instance && -d $WS_HOME/.git && -f $WS_HOME/.gitignore ]] ||
  fail 'the instance: kind instance, a repository, its .gitignore'
git config -f "$WS_HOME/.ws/config" --get-regexp '^role\.' >/dev/null || fail 'the instance: its roles'

common=(README.md CLAUDE.md .ws/config .ws/manifest .claude/README.md .claude/rules/README.md .claude/handoffs/README.md
  .claude/sessions.json docs/adr/README.md)
colcon=(docs plans issues prs repports scratchpads archived packages)
for kind in autoproj unreal-dev packages; do
  dir=$WS_HOME/test/t-$kind
  source=(--source https://example.com/org/the_conf.git --branch b1)
  [[ $kind == packages ]] && source=()
  out=$("$ws" workspace new t-$kind --group test --kind $kind "${source[@]}" --no-plugins 2>&1) ||
    { fail "ws workspace new ($kind): $out"; continue; }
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
  if [[ $kind != packages ]]; then
    grep -q 'https://example.com/org/the_conf.git' "$dir/README.md" || fail "$kind: README names the buildconf"
    [[ $(git config -f "$dir/.ws/config" source.url) == https://example.com/org/the_conf.git &&
      $(git config -f "$dir/.ws/config" source.branch) == b1 ]] || fail "$kind: [source] url and branch"
  fi
  [[ $(git config -f "$WS_HOME/.ws/config" "workspace.t-$kind.path") == test/t-$kind ]] || fail "$kind: not listed in the instance"
  [[ -d $dir/.git && -f $dir/.gitignore && -z $(git -C "$dir" log --oneline 2>/dev/null) ]] ||
    fail "$kind: a git repository, with its .gitignore, nothing committed"
  tracked=$(git -C "$dir" ls-files -o --exclude-standard)
  grep -qE '^(README.md|CLAUDE.md|\.ws/config|\.claude/README.md)$' <<<"$tracked" || fail "$kind: the workspace files are not tracked"
  grep -qE '^(\.claude/sessions.json|scratchpads/)' <<<"$tracked" && fail "$kind: sessions.json or scratchpads/ tracked"
  mkdir -p "$dir/src/p" "$dir/build" && touch "$dir/src/p/f" "$dir/build/f"
  git -C "$dir" ls-files -o --exclude-standard | grep -qE '^(src|build)/' && fail "$kind: src/ or build/ tracked"
  [[ $kind == unreal-dev ]] && { git -C "$dir" check-ignore -q env.sh && fail 'unreal-dev: env.sh (written by ws) ignored'; }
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
  out=$("$ws" workspace new t-$kind-again --kind $kind --path "$dir" --no-plugins 2>&1) &&
    fail "$kind: a second workspace in the same folder accepted"
  [[ $(cat "$dir/README.md") == changed ]] || fail "$kind: a refused run overwrote"
done
"$ws" workspace new t-autoproj --kind autoproj --no-plugins >/dev/null 2>&1 && fail 'a name the instance knows accepted'
"$ws" workspace new Bad_Name --kind packages --no-plugins >/dev/null 2>&1 && fail 'a name with capitals or _ accepted'
out=$("$ws" workspace new g/n --kind packages --no-plugins 2>&1) && fail '<group>/<name> accepted'
grep -q -- '--group g' <<<"$out" || fail "<group>/<name>: the message names --group ($out)"
"$ws" workspace new t-src --kind packages --source https://example.com/x.git --no-plugins >/dev/null 2>&1 &&
  fail '--source accepted for kind packages'
"$ws" workspace new t-other --kind other --no-plugins >/dev/null 2>&1 && fail 'unknown kind accepted'
out=$("$ws" workspace new solo --kind packages --no-plugins --url https://github.com/someone/ws-solo.git 2>&1) ||
  fail "a workspace without a group: $out"
[[ -f $WS_HOME/solo/.ws/config && -z $(git config -f "$WS_HOME/solo/.ws/config" workspace.group) ]] ||
  fail 'without a group: ~/ws/<name>, no group in .ws/config'
[[ $(git config -f "$WS_HOME/.ws/config" workspace.solo.url) == https://github.com/someone/ws-solo.git ]] ||
  fail '--url listed in the instance'
grep -q 'gh repo create someone/ws-solo --private' <<<"$out" && ! grep -q 'add-topic' <<<"$out" ||
  fail "the gh command for the remote ($out)"
grep -q '](\.\./README.md)' "$WS_HOME/solo/README.md" || fail 'without a group: the README links one level up'
"$ws" workspace new t-dry --kind autoproj --no-plugins --dry-run >/dev/null 2>&1
[[ -e $WS_HOME/t-dry || -n $(git config -f "$WS_HOME/.ws/config" workspace.t-dry.path) ]] && fail '--dry-run wrote files'
"$ws" new test/t --kind packages >/dev/null 2>&1; [[ $? == 2 ]] || fail 'ws new: removed, exit 2'
((status)) || echo '   ws workspace new: the instance, the three kinds, repositories, listing, names, dry run checked'
exit $status
