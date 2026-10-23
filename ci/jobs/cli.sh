#!/usr/bin/env bash
# The ws CLI: every command in ~/ws/lib/ws compiles; `ws help` in and out of a workspace; the removed commands name
# their replacement and exit 2; -C; a workspace command outside a workspace fails with one line. In a sandbox (a fake
# HOME, ws.search pointing at made-up workspaces): `ws activate` driven on its stdin (~/.bashrc then env.sh, the
# variables, the prompt fallback, wcd, deactivate, switching without nesting, --root), `ws deactivate` as a plain
# command, `ws exec`, `ws config` (local, global, the computed workspace.root and workspace.active), `ws manifest`
# (add, remove, sync, list, available; edit is interactive and not tested), `ws ide`; `ws claude` on a copy of the
# session registry with a fake claude (refresh requests, the SessionStart hooks' silence during setups, parallel
# refresh, the fork notice, Docker-style names from .ws/config).
# `ws activate <path>` takes the deepest workspace holding the path.
# `ws ide` opens nothing and exits 2 when the workspace has no .code-workspace.
set -uo pipefail
root=${WS_ROOT:-}
ws=$WS_TOOL/bin/ws
wc=$WS_TOOL/lib/ws/ws-claude
status=0
fail() { echo "   FAIL: $*"; status=1; }
for need in "$ws" "$wc" "$WS_TOOL/lib/ws/common.sh"; do [[ -e $need ]] || { echo "   missing $need"; status=1; }; done
((status)) && exit $status

for command in "$WS_TOOL"/lib/ws/ws-* "$WS_TOOL/lib/ws/common.sh" "$WS_TOOL/lib/ws/completion.bash"; do
  if head -1 "$command" | grep -q python; then
    python3 -c 'import ast, sys; ast.parse(open(sys.argv[1]).read(), sys.argv[1])' "$command" 2>/dev/null ||
      fail "${command##*/} compiles"
  else bash -n "$command" || fail "${command##*/} parses"; fi
done
"$ws" claude --help >/dev/null 2>&1 || fail 'ws claude --help'
if [[ -n $root ]]; then
  "$ws" -C "$root" claude list >/dev/null 2>&1 || fail 'ws -C <workspace> claude list (real registry)'
fi

sandbox=$(mktemp -d)
trap 'rm -rf "$sandbox"' EXIT
act=$sandbox/home
mkdir -p "$act/ws/grp/one" "$act/ws/grp/two" "$act/.config/ws" "$sandbox/bin"
mkconf() {  # mkconf <root> <name> <kind>
  mkdir -p "$1/.ws"
  git config -f "$1/.ws/config" workspace.name "$2"
  git config -f "$1/.ws/config" workspace.kind "$3"
  git config -f "$1/.ws/config" workspace.group grp
}
mkconf "$act/ws/grp/one" one unreal-dev
mkconf "$act/ws/grp/two" two autoproj
printf 'export ONE_LOADED=yes\n' >"$act/ws/grp/one/env.sh"
printf 'export TWO_LOADED=yes\n' >"$act/ws/grp/two/env.sh"
git config -f "$act/.config/ws/config" ws.search "$act/ws/*/*/"
# A clean environment: the sandbox HOME, no workspace from the caller.
sb() { env -i HOME="$act" PATH="$sandbox/bin:/usr/bin:/bin" TERM=dumb "$@"; }
one=$act/ws/grp/one two=$act/ws/grp/two

# --- help, removed commands, -C, no workspace ---------------------------------------------------------------------
out=$(cd / && sb "$ws" help 2>&1) || fail 'ws help outside a workspace'
grep -q 'activate' <<<"$out" && grep -q 'in a workspace' <<<"$out" || fail "ws help outside: anywhere commands and the workspace line ($out)"
grep -qE '^  (manifest|housekeeping) ' <<<"$out" && fail 'ws help outside lists workspace commands as runnable'
out=$(sb WS_ACTIVE="$one" "$ws" help 2>&1)
grep -q "^one (unreal-dev) at ~/ws/grp/one" <<<"$out" || fail "ws help inside: header <name> (<kind>) at <root> ($out)"
grep -qE '^  housekeeping ' <<<"$out" || fail 'ws help inside lists the workspace commands'
for command in init root cd update test lint mermaid packages enter new setup; do
  out=$(sb "$ws" $command 2>&1); code=$?
  [[ $code == 2 && $(wc -l <<<"$out") == 1 && -n $out ]] || fail "ws $command: removed, one line and exit 2 (got $code: $out)"
done
[[ $(cd / && sb "$ws" -C "$one" config workspace.name) == one ]] || fail 'ws -C <path> config workspace.name'
[[ $(cd / && sb "$ws" -C two config workspace.name) == two ]] || fail 'ws -C <name> (found through ws.search)'
sb "$ws" -C nope config workspace.name >/dev/null 2>&1; [[ $? == 2 ]] || fail 'ws -C of an unknown workspace exits 2'
out=$(cd "$one" && sb "$ws" manifest list 2>&1); code=$?
[[ $code != 0 ]] && grep -q 'no active workspace' <<<"$out" ||
  fail "a workspace command outside one fails, even from inside its folder ($code: $out)"
out=$(sb CLAUDE_PROJECT_DIR="$two" "$ws" config workspace.name 2>&1)
[[ $out == two ]] || fail "CLAUDE_PROJECT_DIR holding .ws/config is the workspace ($out)"

# --- config -------------------------------------------------------------------------------------------------------
[[ $(sb "$ws" -C one config workspace.root) == "$one" ]] || fail 'ws config workspace.root (computed)'
[[ $(sb "$ws" -C one config --get workspace.root) == "$one" ]] || fail 'ws config --get workspace.root'
[[ $(sb "$ws" -C one config workspace.active) == false ]] || fail 'ws config workspace.active outside: false'
[[ $(sb WS_ACTIVE="$one" "$ws" config workspace.active) == true ]] || fail 'ws config workspace.active in the active one: true'
out=$(sb "$ws" -C one config --list)
grep -q '^workspace.name=one$' <<<"$out" && grep -q "^workspace.root=$one$" <<<"$out" ||
  fail "ws config --list: the file's keys and the computed ones ($out)"
sb "$ws" -C one config unreal-dev.sources :g: && [[ $(git config -f "$one/.ws/config" unreal-dev.sources) == :g: ]] ||
  fail 'ws config <key> <value> writes .ws/config'
sb "$ws" -C one config --unset unreal-dev.sources && ! git config -f "$one/.ws/config" unreal-dev.sources >/dev/null ||
  fail 'ws config --unset'
sb "$ws" -C one config workspace.root /x >/dev/null 2>&1 && fail 'workspace.root is read-only'
[[ $(sb "$ws" config --global ws.search) == "$act/ws/*/*/" ]] || fail 'ws config --global reads ~/.config/ws/config'
sb "$ws" config --global --add ws.search "$sandbox/other/*/" &&
  [[ $(git config -f "$act/.config/ws/config" --get-all ws.search | wc -l) == 2 ]] || fail 'ws config --global --add'
git config -f "$act/.config/ws/config" --unset ws.search "$sandbox/other/.*" || true

# --- activate, deactivate, wcd ------------------------------------------------------------------------------------
cat >"$act/.bashrc" <<'EOF'
export BASHRC_LOADED=yes
PS1='$ '
EOF
mkdir -p "$one/a/b" "$act/elsewhere"
drive() {  # drive <folder> <ws args...> <<< script: an activated shell reading its commands from stdin
  local folder=$1; shift
  (cd "$folder" && sb WS_TARGET=/elsewhere WS_ROOT=/elsewhere AUTOPROJ_CURRENT_ROOT=/elsewhere "$ws" "$@" 2>/dev/null)
}
out=$(drive "$act/elsewhere" activate one <<'EOF'
echo "rc=$BASHRC_LOADED env=$ONE_LOADED active=$WS_ACTIVE root=$WS_ROOT name=$WS_NAME target=[${WS_TARGET:-}] ap=[${AUTOPROJ_CURRENT_ROOT:-}]"
echo "pwd=$PWD"
echo "ps1=$PS1"
wcd; echo "wcd=$PWD"
wcd one a/b; echo "wcd2=$PWD"
wcd two; echo "wcd3=$PWD"
echo "pid=$$"
ws activate two
echo "switched name=$WS_NAME env=$TWO_LOADED pid=$$"
deactivate
echo "after deactivate"
EOF
)
grep -q "^rc=yes env=yes active=$one root=$one name=one target=\[\] ap=\[\]$" <<<"$out" ||
  fail "ws activate: ~/.bashrc, env.sh, WS_ACTIVE/WS_ROOT/WS_NAME, the caller's cleared ($out)"
grep -q "^pwd=$act/elsewhere$" <<<"$out" || fail 'ws activate starts in the current folder'
grep -qE '^ps1=\((one|\$\{?WS_NAME\}?)\) \$ $' <<<"$out" || fail 'ws activate: (name) in front of a PS1 that does not show the workspace'
grep -q "^wcd=$one$" <<<"$out" || fail 'wcd: the active root'
grep -q "^wcd2=$one/a/b$" <<<"$out" || fail 'wcd <name> <folder>'
grep -q "^wcd3=$two$" <<<"$out" || fail 'wcd <name>'
pid=$(sed -n 's/^pid=//p' <<<"$out")
grep -q "^switched name=two env=yes pid=$pid$" <<<"$out" || fail "ws activate <other> replaces the shell, no nesting ($out)"
grep -q 'after deactivate' <<<"$out" && fail 'deactivate leaves the shell'
out=$(drive "$act/elsewhere" activate --root two <<<'echo "pwd=$PWD"')
grep -q "^pwd=$two$" <<<"$out" || fail "ws activate --root starts in the root ($out)"
# A path names the deepest workspace holding it; the shell stays in the current folder.
out=$(drive "$one/a/b" activate . <<<'echo "active=$WS_ACTIVE pwd=$PWD"')
grep -q "^active=$one pwd=$one/a/b$" <<<"$out" || fail "ws activate . from a folder inside a workspace ($out)"
mkconf "$one/a/inner" inner packages
mkdir -p "$one/a/inner/src"
out=$(drive "$act/elsewhere" activate "$one/a/inner/src" <<<'echo "active=$WS_ACTIVE"')
grep -q "^active=$one/a/inner$" <<<"$out" || fail "ws activate <path>: the deepest workspace holding it ($out)"
rm -rf "$one/a/inner"
out=$(cd "$act/elsewhere" && sb "$ws" activate . 2>&1 </dev/null)
grep -q "no workspace '.' holds that path" <<<"$out" || fail "ws activate . outside every workspace fails and says so ($out)"
printf 'export BASHRC_LOADED=yes\nPS1='"'"'[$WS_NAME] $ '"'"'\n' >"$act/.bashrc"
out=$(drive "$act" activate one <<<'echo "ps1=$PS1"')
grep -q '^ps1=\[\$WS_NAME\] \$ $' <<<"$out" || fail "a PS1 that uses WS_NAME is left alone ($out)"
out=$(drive "$act" activate nope <<<'echo inside' 2>&1)
grep -q inside <<<"$out" && fail 'ws activate of an unknown workspace opens no shell'
out=$(sb WS_ACTIVE="$one" "$ws" deactivate 2>&1)
grep -q 'exit' <<<"$out" || fail "ws deactivate as a plain command says to exit ($out)"
out=$(sb "$ws" activate --print-wcd 2>&1)
grep -q 'wcd()' <<<"$out" || fail 'ws activate --print-wcd prints the function'

# --- exec ---------------------------------------------------------------------------------------------------------
out=$(cd "$act" && sb WS_ROOT=/elsewhere WS_ACTIVE=/elsewhere AUTOPROJ_CURRENT_ROOT=/elsewhere \
  "$ws" exec two sh -c 'echo "loaded=$TWO_LOADED name=$WS_NAME active=$WS_ACTIVE ap=[$AUTOPROJ_CURRENT_ROOT] pwd=$PWD"')
grep -q "loaded=yes name=two active=$two ap=\[\] pwd=$act\$" <<<"$out" || fail "ws exec environment ($out)"
sb "$ws" exec two sh -c 'exit 7'; [[ $? == 7 ]] || fail 'ws exec keeps the exit status'
[[ $(sb "$ws" exec two printf '%s|' 'a b' c) == 'a b|c|' ]] || fail 'ws exec keeps the arguments'
sb "$ws" exec nope true 2>/dev/null && fail 'ws exec of an unknown workspace'

# --- ide (dry run: prints the code command) -----------------------------------------------------------------------
echo '{}' >"$one/one.code-workspace"
printf '#!/bin/sh\n' >"$sandbox/bin/code" && chmod +x "$sandbox/bin/code"   # a stand-in for VS Code
out=$(sb WS_IDE_DRY_RUN=1 bash -c '"$0" ide one; "$0" ide nope 2>&1; WS_ACTIVE=$1 "$0" ide' "$ws" "$one")
[[ $(grep -c "^code $one/one.code-workspace$" <<<"$out") == 2 ]] || fail "ws ide opens the .code-workspace; no name: the active one ($out)"
grep -q "no workspace 'nope'" <<<"$out" || fail 'ws ide of an unknown workspace'
out=$(sb WS_IDE_DRY_RUN=1 "$ws" ide two 2>&1); code=$?
[[ $code == 2 && $out == *"no ~/ws/grp/two/two.code-workspace"* && $out != *"code $two"* ]] ||
  fail "ws ide without the .code-workspace opens nothing, names the file and exits 2 ($code: $out)"

# --- manifest -----------------------------------------------------------------------------------------------------
pk=$one
mkdir -p "$pk/src/alpha" "$pk/src/Proj/Plugins/Beta" "$pk/src/notapkg"
touch "$pk/src/alpha/package.xml" "$pk/src/Proj/Proj.uproject" "$pk/src/Proj/Plugins/Beta/Beta.uplugin"
man() { sb "$ws" -C "$pk" manifest "$@"; }
[[ $(man available | grep -o 'src/[^ ]*' | LC_ALL=C sort | tr '\n' ' ') == 'src/Proj src/Proj/Plugins/Beta src/alpha ' ]] ||
  fail "ws manifest available: $(man available)"
man add alpha Beta >/dev/null || fail 'ws manifest add'
[[ $(git config -f "$pk/.ws/manifest" package.Beta.path) == src/Proj/Plugins/Beta ]] || fail 'ws manifest add records the path'
[[ $(readlink "$pk/packages/Beta") == ../src/Proj/Plugins/Beta && -f $pk/packages/COLCON_IGNORE ]] ||
  fail 'ws manifest add: relative link and COLCON_IGNORE'
man add nope >/dev/null 2>&1 && fail 'ws manifest add of an unknown name'
man remove alpha >/dev/null && [[ ! -e $pk/packages/alpha ]] && ! git config -f "$pk/.ws/manifest" package.alpha.path >/dev/null ||
  fail 'ws manifest remove: the link and the section'
rm "$pk/packages/Beta" && ln -s ../src/alpha "$pk/packages/stray"
man sync >/dev/null
[[ -L $pk/packages/Beta && ! -e $pk/packages/stray ]] || fail 'ws manifest sync: links added, a stray one removed'
man list | grep -q 'Beta' || fail 'ws manifest list'
mv "$pk/src/Proj" "$pk/src/Gone" && man list | grep -qE 'Beta.*(broken|missing)' || fail 'ws manifest list flags broken links'
out=$(sb WS_ACTIVE="$pk" "$ws" manifest list 2>&1) && grep -q Beta <<<"$out" || fail 'ws manifest acts on the active workspace'
# kind packages: every folder directly under src/ is a package, no COLCON_IGNORE; exec and activate need no env.sh
kp=$sandbox/kp
mkconf "$kp" kp packages
mkdir -p "$kp/src/tool/lib" "$kp/src/.hidden" "$kp/src/ros/sub"
touch "$kp/src/ros/sub/package.xml"
[[ $(sb "$ws" -C "$kp" manifest available | grep -o 'src/[^ ]*' | LC_ALL=C sort | tr '\n' ' ') == 'src/ros src/ros/sub src/tool ' ]] ||
  fail "ws manifest available (kind packages): $(sb "$ws" -C "$kp" manifest available)"
sb "$ws" -C "$kp" manifest add tool >/dev/null && [[ $(readlink "$kp/packages/tool") == ../src/tool ]] ||
  fail 'ws manifest add (kind packages)'
[[ -e $kp/packages/COLCON_IGNORE ]] && fail 'ws manifest sync (kind packages) wrote a COLCON_IGNORE'
sb "$ws" -C "$kp" manifest sync --check >/dev/null || fail 'ws manifest sync --check (kind packages) wants a COLCON_IGNORE'
[[ $(sb "$ws" exec "$kp" sh -c 'echo "$WS_NAME $WS_ROOT"' 2>&1) == "kp $kp" ]] || fail 'ws exec (kind packages, no env.sh)'
sb "$ws" activate --dry-run "$kp" >/dev/null 2>&1 || fail 'ws activate --dry-run (kind packages, no env.sh)'

# --- the default search: the instance (WS_HOME) first, then the workspaces under it (WS_HOME/*/, WS_HOME/*/*/) ---
home=$act/home-ws
mkdir -p "$home/.ws" "$home/g/w/.ws"
git config -f "$home/.ws/config" workspace.name top
git config -f "$home/.ws/config" workspace.kind instance
git config -f "$home/g/w/.ws/config" workspace.name w
found=$(env -i HOME="$act" PATH=/usr/bin:/bin WS_HOME="$home" WS_GLOBAL_CONFIG=/nonexistent bash -c \
  "source '$WS_TOOL/lib/ws/common.sh'; ws_list")
[[ $found == "$(readlink -f "$home")"$'\n'"$(readlink -f "$home/g/w")" ]] ||
  fail "default search: WS_HOME, then WS_HOME/<group>/<name> (got $found)"
found=$(env -i HOME="$act" PATH=/usr/bin:/bin WS_HOME="$home" WS_GLOBAL_CONFIG=/nonexistent bash -c \
  "source '$WS_TOOL/lib/ws/common.sh'; ws_find top")
[[ $found == "$(readlink -f "$home")" ]] || fail "ws_find: the instance by its name (got $found)"

# --- ws claude on a copy of a registry ----------------------------------------------------------------------------
cws=$sandbox/ws
mkdir -p "$cws/.claude"
# a copy of the workspace's registry when it has entrypoints, else a made-up one
if [[ -n $root && -f $root/.claude/sessions.json ]] &&
  python3 -c 'import json, sys; sys.exit(len(json.load(open(sys.argv[1]))["entrypoints"]) < 2)' "$root/.claude/sessions.json" 2>/dev/null; then
  cp "$root/.claude/sessions.json" "$cws/.claude/"
else
  cat >"$cws/.claude/sessions.json" <<'EOF'
{"entrypoints": {"ci-a": {"id": "11111111-1111-4111-8111-111111111111", "scope": "workspace"},
                 "ci-a/pkg": {"id": "22222222-2222-4222-8222-222222222222", "scope": "pkg"}}, "forks": {}}
EOF
fi
mkconf "$cws" ci-ws autoproj
cp "$CI_DIR/lib/fake-claude" "$sandbox/bin/claude"
# Every input ws-claude resolves a workspace from points at the sandbox copy; never at a real workspace.
export WS_TARGET=$cws WS_ACTIVE=$cws WS_ROOT=$cws PATH=$sandbox/bin:$PATH
unset CLAUDE_PROJECT_DIR
cd "$cws" || exit 1
[[ $(WS_HOME=$WS_HOME bash -c '. "$WS_TOOL/lib/ws/common.sh"; ws_resolve') == "$(readlink -f "$cws")" ]] ||
  { echo "   FAIL: the sandbox is not the resolved workspace: stopping before ws claude writes anything"; exit 1; }
registry=$cws/.claude/sessions.json
mc() { python3 "$wc" "$@"; }

read -r entry fork < <(python3 - "$registry" <<'PY'
import json, sys, uuid
path = sys.argv[1]
registry = json.load(open(path))
entry = sorted(registry['entrypoints'])[0]
for e in registry['entrypoints'].values():
    e.pop('refresh_requests', None)
fork = str(uuid.uuid4())
registry['forks'][fork] = {'name': 'test:fork', 'entrypoint': entry, 'created': '2026-01-01T00:00:00'}
json.dump(registry, open(path, 'w'))
print(entry, fork)
PY
)
second=$(python3 -c 'import json, sys; print(sorted(json.load(open(sys.argv[1]))["entrypoints"])[-1])' "$registry")

mc refresh | grep -q 'no refresh requests' || fail 'refresh with no requests'
CLAUDE_CODE_SESSION_ID=$fork mc refresh --request 'test reason' | grep -q "$entry: 1 refresh" || fail 'refresh --request'
mc refresh | grep -q 'test reason' || fail 'refresh lists the request'
mc refresh --request x "$entry" "$second" >/dev/null 2>&1 && fail '--request with two entrypoints'
hook=$(echo "{\"session_id\": \"$fork\", \"hook_event_name\": \"SessionStart\"}" | mc refresh --hook)
grep -q 'additionalContext' <<<"$hook" || fail 'refresh --hook tells a fork'
hook=$(echo "{\"session_id\": \"$fork\", \"hook_event_name\": \"SessionStart\"}" |
  env -u WS_TARGET CLAUDE_PROJECT_DIR="$cws" "$ws" -C "$cws" claude refresh --hook)
grep -q 'additionalContext' <<<"$hook" || fail 'the hooks.json form: ws -C "$CLAUDE_PROJECT_DIR" claude refresh --hook'
[[ -z $(echo "{\"session_id\": \"$fork\"}" | WS_SETUP=1 mc refresh --hook) ]] ||
  fail 'refresh --hook quiet in setup'
[[ -z $(echo "{\"session_id\": \"$fork\", \"hook_event_name\": \"SessionStart\"}" | WS_SETUP=1 mc peers --hook) ]] ||
  fail 'peers --hook quiet in setup'
mc refresh "$entry" no-such-entrypoint >/dev/null 2>&1 && fail 'refresh of an unknown entrypoint'
out=$(mc fork "$entry" probe </dev/null)
grep -q 'waiting for a refresh' <<<"$out" || fail 'fork shows pending requests'
grep -q 'fake claude .*--resume' <<<"$out" || fail 'fork execs claude --resume'
start=$(date +%s)
out=$(FAKE_CLAUDE_DELAY=2 mc refresh "$entry" "$second")
(($(date +%s) - start < 4)) || fail 'refresh of two entrypoints runs in parallel'
grep -q 'refresh request(s) answered' <<<"$out" || fail 'refresh answers requests'
mc refresh | grep -q 'no refresh requests' || fail 'requests cleared after refresh'
"$ws" claude list >/dev/null 2>&1 || fail 'ws claude list (sandbox, through the CLI)'

# Docker-style names: <workspace> from .ws/config, <workspace>/<package-with-dashes>, <entrypoint>:<topic>
mkdir -p "$cws/src/foo_bar"
mc entrypoint add workspace </dev/null | grep -q 'entrypoint ci-ws ->' || fail 'entrypoint add workspace names it from .ws/config'
mc entrypoint add foo_bar </dev/null | grep -q 'entrypoint ci-ws/foo-bar ->' || fail 'entrypoint add <package>: <workspace>/<package-with-dashes>'
mc entrypoint add foo_bar --name custom </dev/null | grep -q 'entrypoint custom ->' || fail 'entrypoint add --name'
mc entrypoint add workspace >/dev/null 2>&1 </dev/null && fail 'entrypoint add refuses an existing name'
python3 -c 'import json, sys; e = json.load(open(sys.argv[1]))["entrypoints"]; sys.exit(not (e["ci-ws"]["scope"] == "workspace" and e["ci-ws/foo-bar"]["scope"] == "foo_bar"))' \
  "$registry" || fail 'entrypoint scopes recorded (package scope keeps its folder name)'
named() { mc fork "$@" </dev/null | grep -o -- ' -n [^ ]*' | cut -c5-; }
[[ $(named ci-ws topic) == ci-ws:topic ]] || fail 'fork of the workspace entrypoint: <workspace>:<topic>'
[[ $(named ci-ws/foo-bar deck) == ci-ws/foo-bar:deck ]] || fail 'fork of a package entrypoint: <workspace>/<package>:<topic>'
[[ $(named ci-ws other:whole) == other:whole ]] || fail 'a topic with a colon is the whole name'
[[ $(named ci-ws t --name exact) == exact ]] || fail 'fork --name overrides'
# Claude Code writes a transcript only at the first message: a fork with one keeps its name; a fork quit before one
# (registry entry, no transcript) gives it up to the next fork, and resume and prune say so. HOME is the sandbox's.
hc() { HOME=$sandbox/home python3 "$wc" "$@"; }
project=$(HOME=$sandbox/home python3 - "$wc" <<'PY'
import importlib.machinery, importlib.util, sys
loader = importlib.machinery.SourceFileLoader('ws_claude', sys.argv[1])
module = importlib.util.module_from_spec(importlib.util.spec_from_loader('ws_claude', loader))
loader.exec_module(module)
print(module.PROJECT_DIR)
PY
)
fork_id() { python3 -c 'import json, sys; print(next(i for i, f in json.load(open(sys.argv[1]))["forks"].items() if f["name"] == sys.argv[2]))' "$registry" "$1"; }
mkdir -p "$project"
echo '{}' >"$project/$(fork_id ci-ws:topic).jsonl"
hc fork ci-ws topic >/dev/null 2>&1 </dev/null && fail 'fork refuses a name taken'
hc fork ci-ws unstarted >/dev/null </dev/null
old=$(fork_id ci-ws:unstarted)
out=$(hc resume ci-ws:unstarted 2>&1) && fail 'resume of a fork never started fails'
[[ $out == *'quit before its first message'* ]] || fail "resume explains a fork never started (got $out)"
out=$(hc fork ci-ws unstarted </dev/null 2>&1)
[[ $out == *"dropped the fork ci-ws:unstarted"* ]] || fail "fork drops a fork never started that has the name (got $out)"
[[ $(fork_id ci-ws:unstarted) != "$old" ]] || fail 'fork records the new session in place of the one never started'
hc prune --yes </dev/null | grep -q 'ci-ws:unstarted .*never started' || fail 'prune lists a fork never started'
python3 -c 'import json, sys; f = json.load(open(sys.argv[1]))["forks"].values(); sys.exit(any(x["name"] == "ci-ws:unstarted" for x in f) or not any(x["name"] == "ci-ws:topic" for x in f))' \
  "$registry" || fail 'prune removes a fork never started and keeps one with a transcript'
mc entrypoint tag ci-ws/foo-bar fb >/dev/null || fail 'entrypoint tag'
[[ $(named ci-ws/foo-bar t2) == fb:t2 ]] || fail 'an entrypoint with a tag names its forks <tag>:<topic>'
python3 - "$wc" <<'PY' || fail 'setup prompts name the workspace from .ws/config and keep the fork wording'
import importlib.machinery, importlib.util, sys
loader = importlib.machinery.SourceFileLoader('ws_claude', sys.argv[1])
module = importlib.util.module_from_spec(importlib.util.spec_from_loader('ws_claude', loader))
loader.exec_module(module)
for prompt in (module.setup_prompt('ci-ws', 'workspace'), module.setup_prompt('ci-ws/foo-bar', 'foo_bar')):
    assert 'the workspace `ci-ws`' in prompt, prompt
    assert module.FORKED_LATER in prompt, prompt
PY

((status)) || echo '   help, removed commands, -C, config, activate, wcd, deactivate, exec, ide, manifest, the default search and ws claude checked'
exit $status
