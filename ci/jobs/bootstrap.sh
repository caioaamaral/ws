#!/usr/bin/env bash
# `ws bootstrap`: with no workspace, the machine only (the links, the built-in templates, idempotent); from the URL of
# an instance (local bare repositories, no network), on a new machine (another HOME), it clones the instance into ~/ws,
# then each workspace it lists into its path, then a workspace's [source] into its folder, and gives the same tree as
# the original, minus the packages and what each repository ignores; it prints the kind's build steps and the
# packages to clone; run again, it clones nothing; it adds the allow rules and the OpenTelemetry variables to every
# workspace found, once, keeping the rules and the values already there, and none of the variables where
# CLAUDE_CODE_ENABLE_TELEMETRY is 0; it links claude-metrics. A workspace's URL alone goes to ~/ws/<group>/<name>,
# read from its .ws/config; a URL with no workspace in it is refused.
set -uo pipefail
ws=$WS_TOOL/bin/ws
status=0
fail() { echo "   FAIL: $*"; status=1; }
sandbox=$(mktemp -d)
unset WS_TARGET WS_ACTIVE CLAUDE_PROJECT_DIR XDG_DATA_HOME XDG_BIN_HOME XDG_STATE_HOME XDG_CONFIG_HOME WS_DATA \
  BASH_COMPLETION_USER_DIR
trap 'rm -rf "$sandbox"' EXIT
export GIT_CONFIG_GLOBAL=$sandbox/gitconfig
git config --global user.name ci && git config --global user.email ci@example.com
git config --global init.defaultBranch main
remotes=$sandbox/remotes
mkdir -p "$remotes"

# --- the first machine: an instance, a packages workspace with a package, an autoproj workspace with a buildconf ---
export HOME=$sandbox/one WS_HOME=$sandbox/one/ws
mkdir -p "$HOME"
out=$("$ws" bootstrap 2>&1) || fail "ws bootstrap, the machine only: $out"
grep -q 'the machine only' <<<"$out" && [[ -L $HOME/.local/bin/ws && -d $HOME/.local/share/ws/templates ]] ||
  fail "the machine only: the ws link and the templates ($out)"
[[ $(readlink "$HOME/.local/bin/claude-metrics") == "$WS_TOOL/bin/claude-metrics" ]] ||
  fail "the machine only: the claude-metrics link ($out)"
git init -q --bare "$remotes/conf.git"
git clone -q "$remotes/conf.git" "$sandbox/conf" 2>/dev/null && echo manifest >"$sandbox/conf/manifest" &&
  git -C "$sandbox/conf" add -A && git -C "$sandbox/conf" commit -qm conf && git -C "$sandbox/conf" push -q origin main
"$ws" workspace new hub-9 --kind instance >/dev/null 2>&1 || fail 'the instance'
"$ws" workspace new pk --kind packages --no-plugins --url "$remotes/ws-pk.git" >/dev/null 2>&1 || fail 'workspace pk'
"$ws" workspace new sim --group grp --kind autoproj --source "$remotes/conf.git" --no-plugins \
  --url "$remotes/ws-sim.git" >/dev/null 2>&1 || fail 'workspace sim'
"$ws" -C pk package new tool-a >/dev/null 2>&1 || fail 'package tool-a'
mkdir -p "$WS_HOME/pk/scratchpads/x" && touch "$WS_HOME/pk/scratchpads/x/f" "$WS_HOME/pk/.claude/settings.local.json"
for pair in pk:pk sim:grp/sim; do
  git -C "$WS_HOME/${pair#*:}" add -A && git -C "$WS_HOME/${pair#*:}" commit -qm init
  git clone -q --bare "$WS_HOME/${pair#*:}" "$remotes/ws-${pair%%:*}.git"
done
git -C "$WS_HOME" add -A && git -C "$WS_HOME" commit -qm init && git clone -q --bare "$WS_HOME" "$remotes/ws-hub-9.git"
tree() {  # tree <ws home>: the files each repository tracks, and the upstream's
  (cd "$1" && { git ls-files; for w in pk grp/sim; do git -C "$w" ls-files | sed "s|^|$w/|"; done
    git -C grp/sim/autoproj ls-files | sed 's|^|grp/sim/autoproj/|'; } | sort)
}
"$ws" -C sim bootstrap >/dev/null 2>&1 || fail 'ws -C sim bootstrap on the first machine'
expected=$(tree "$WS_HOME")

# --- a new machine: one command from the instance's URL ---------------------------------------------------------------
export HOME=$sandbox/two WS_HOME=$sandbox/two/ws
mkdir -p "$HOME"
out=$("$ws" bootstrap "$remotes/ws-hub-9.git" 2>&1) || fail "ws bootstrap <instance url>: $out"
[[ $(git config -f "$WS_HOME/.ws/config" workspace.name) == hub-9 ]] || fail "the instance cloned into ~/ws ($out)"
[[ -f $WS_HOME/pk/.ws/config && -f $WS_HOME/grp/sim/.ws/config ]] || fail "the listed workspaces cloned ($out)"
[[ -f $WS_HOME/grp/sim/autoproj/manifest ]] || fail "the [source] cloned into autoproj/ ($out)"
[[ $(tree "$WS_HOME") == "$expected" ]] || fail "not the same tree: $(diff <(echo "$expected") <(tree "$WS_HOME") | head -5)"
[[ -e $WS_HOME/pk/src/tool-a || -e $WS_HOME/pk/scratchpads || -e $WS_HOME/pk/.claude/settings.local.json ]] &&
  fail 'a package, scratchpads/ or settings.local.json came along'
grep -q 'ruby autoproj_install' <<<"$out" || fail "autoproj: the build steps ($out)"
grep -q 'clone the packages into src/ (tool-a)' <<<"$out" || fail "packages: the packages to clone ($out)"
[[ -z $(find "$WS_HOME" -maxdepth 1 -name '.bootstrap.*') ]] || fail 'the staging folder left behind'
out=$("$ws" -C hub-9 bootstrap 2>&1) || fail "ws bootstrap again: $out"
grep -q '  clone ' <<<"$out" && fail "run again, it clones ($out)"

# --- the settings: added to each workspace found, once, keeping the rules and the values already there ------------
printf '{"permissions": {"allow": ["Bash(make:*)"]}, "env": {"OTEL_EXPORTER_OTLP_ENDPOINT": "http://h:1"}}\n' \
  >"$WS_HOME/pk/.claude/settings.json"
out=$("$ws" bootstrap 2>&1)
grep -q "add .*pk/.claude/settings.json" <<<"$out" || fail "ws bootstrap does not add the allow rules ($out)"
allow=$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))["permissions"]["allow"])' \
  "$WS_HOME/pk/.claude/settings.json")
[[ $allow == "['Bash(make:*)', 'Bash(ws claude:*)']" ]] || fail "ws bootstrap drops the rules already there ($allow)"
env=$(python3 -c 'import json, sys; e = json.load(open(sys.argv[1]))["env"]; print(e["OTEL_EXPORTER_OTLP_ENDPOINT"],
  e["CLAUDE_CODE_ENABLE_TELEMETRY"], e["OTEL_LOGS_EXPORTER"])' "$WS_HOME/pk/.claude/settings.json")
[[ $env == "http://h:1 1 otlp" ]] || fail "ws bootstrap: the OpenTelemetry variables, keeping the value there ($env)"
grep -q 'add ' <<<"$("$ws" bootstrap 2>&1)" && fail 'a second ws bootstrap adds the rules again'
printf '{"env": {"CLAUDE_CODE_ENABLE_TELEMETRY": "0"}}\n' >"$WS_HOME/pk/.claude/settings.json"
"$ws" bootstrap >/dev/null 2>&1
env=$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))["env"])' "$WS_HOME/pk/.claude/settings.json")
[[ $env == "{'CLAUDE_CODE_ENABLE_TELEMETRY': '0'}" ]] || fail "ws bootstrap: telemetry turned off, kept off ($env)"

# --- a workspace's URL alone, and a URL with no workspace ---------------------------------------------------------
export HOME=$sandbox/three WS_HOME=$sandbox/three/ws
mkdir -p "$HOME"
out=$("$ws" bootstrap "$remotes/ws-sim.git" 2>&1) || fail "ws bootstrap <workspace url>: $out"
[[ -f $WS_HOME/grp/sim/.ws/config && -f $WS_HOME/grp/sim/autoproj/manifest ]] ||
  fail "a workspace into ~/ws/<group>/<name>, with its source ($out)"
"$ws" bootstrap "$remotes/conf.git" >/dev/null 2>&1 && fail 'a URL with no workspace accepted'
[[ -z $(find "$WS_HOME" -maxdepth 1 -name '.bootstrap.*') ]] || fail 'the staging folder left after a refusal'
((status)) || echo '   ws bootstrap: the machine, an instance on a new machine (same tree minus the packages), a workspace alone checked'
exit $status
