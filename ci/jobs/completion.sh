#!/usr/bin/env bash
# Bash completion of ws, through real TAB presses in an interactive bash (lib/tab.py) with a sandbox HOME, loaded the
# way a user gets it: `ws` on PATH and the completion file in bash-completion's user folder, which loads it at the
# first TAB (without bash-completion: the file sourced). Outside a workspace only the commands that run anywhere are
# offered; with WS_ACTIVE, all of them, and the workspace's data (sessions, packages, ci jobs).
set -uo pipefail
completion=$WS_TOOL/lib/ws/completion.bash
ws=$WS_TOOL/bin/ws
status=0
for need in "$completion" "$ws"; do [[ -f $need ]] || { echo "   missing $need"; status=1; }; done
((status)) && exit $status
bash -n "$completion" || exit 1

sandbox=$(mktemp -d)
trap 'rm -rf "$sandbox"' EXIT
home=$sandbox/home
cws=$home/ws/grp/ci-ws
mkdir -p "$home/bin" "$home/completions" "$home/.config/ws" "$cws/.ws/agents/handoffs" "$cws/.claude" "$cws/src/alpha_pkg"
ln -s "$ws" "$home/bin/ws"
for command in ws wcd; do ln -s "$completion" "$home/completions/$command"; done
git config -f "$home/.config/ws/config" ws.search "$home/ws/*/*/"
git config -f "$cws/.ws/config" workspace.name ci-ws
git config -f "$cws/.ws/config" workspace.kind autoproj
touch "$cws/src/alpha_pkg/package.xml" "$cws/.ws/agents/handoffs/pkg-zeta.md"
if [[ -n ${WS_ROOT:-} && -f $WS_ROOT/.claude/sessions.json ]]; then
  cp "$WS_ROOT/.claude/sessions.json" "$cws/.claude/"
else
  cat >"$cws/.claude/sessions.json" <<'EOF'
{"entrypoints": {"ci-ws": {"id": "11111111-1111-4111-8111-111111111111", "scope": "workspace"},
                 "ci-ws/pkg": {"id": "22222222-2222-4222-8222-222222222222", "scope": "pkg"}},
 "forks": {"33333333-3333-4333-8333-333333333333": {"name": "ci-ws:topic", "entrypoint": "ci-ws"}}}
EOF
fi
read -r entry fork < <(python3 -c 'import json, sys
registry = json.load(open(sys.argv[1]))
entries = [e for e in registry["entrypoints"] if "/" in e]
forks = [f["name"] for f in registry["forks"].values() if ":" in f.get("name", "")]
print(entries[0].split("/")[0] + "/" if entries else "-", forks[0] if forks else "-")' "$cws/.claude/sessions.json")

# The setup line: what a login gives (PATH with ~/.local/bin, bash-completion's user folder); no ws code sourced,
# unless bash-completion is missing.
setup="export PATH='$home/bin':\$PATH BASH_COMPLETION_USER_DIR='$home'; unset WS_ACTIVE WS_TARGET WS_ROOT CLAUDE_PROJECT_DIR"
[[ -f /usr/share/bash-completion/bash_completion ]] || setup+="; . '$completion'"
tab() { HOME=$home XDG_CONFIG_HOME=$home/.config python3 "$CI_DIR/lib/tab.py" "$@"; }

outside=(
  'ws act=activate'
  'ws =activate'
  'ws !=housekeeping'
  'ws !=manifest'
  'ws !=status'
  'ws work=workspace'
  'ws boot=bootstrap'
  'ws workspace new --ki=--kind'
  'ws workspace new --kind ins=instance'
  'ws activate =ci-ws'
  'ws -C =ci-ws'
  'wcd =ci-ws'
)
tab "$home" "$setup" "${outside[@]}" || status=1

inside=(
  'ws cl=claude'
  'ws =housekeeping'
  'ws =manifest'
  'ws claude =refresh'
  'ws claude refresh --=--request'
  'ws claude ep =remove'
  'ws claude br=brief'
  'ws claude brief dr=drop'
  'ws claude brief ask --re=--recommend'
  'ws claude hando=handoff'
  'ws claude handoff --dec=--decline'
  'ws claude handoff --take pkg-z=pkg-zeta'
  'ws claude request --ba=--back'
  'ws manifest =sync'
  'ws stat=status'
  'ws package =new'
  'ws package new --desc=--description'
  'ws manifest add =alpha_pkg'
  'ws ci =markdown'
  'ws config --g=--global'
  'ws config workspace.=workspace.name'
)
[[ $entry != - ]] && inside+=("ws claude refresh ${entry}=${entry}")
[[ $fork != - ]] && inside+=("ws claude resume ${fork%%:*}:${fork#*:}=${fork#*:}")
tab "$cws" "$setup; export WS_ACTIVE='$cws'" "${inside[@]}" || status=1

((status)) || echo "   $((${#outside[@]} + ${#inside[@]})) completion cases (outside a workspace, then with WS_ACTIVE)"
exit $status
