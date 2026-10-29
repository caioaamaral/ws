#!/usr/bin/env bash
# `ws bootstrap`: with no workspace, the machine only (the links, the built-in templates, idempotent); from the URL of
# an instance (local bare repositories, no network), on a new machine (another HOME), it clones the instance into ~/ws,
# then each workspace it lists into its path, then a workspace's [source] into its folder, and gives the same tree as
# the original, minus the packages and what each repository ignores; it prints the kind's build steps and the
# packages to clone; run again, it clones nothing; it adds the allow rules to every workspace found, once, keeping
# the rules already there, and takes out the OpenTelemetry variables an older ws wrote there, but where
# CLAUDE_CODE_ENABLE_TELEMETRY is 0; it installs ws and claude-metrics with uv (a fake uv here), else links them. Once per machine, with a workspace, it adds those
# variables to Claude Code's user settings (said on stderr), links and starts the receiver's service (a fake
# systemctl here) and sets metrics.telemetry, through ws config's apply step; never with the machine only, nor once
# the key is false, which leaves a receiver never set up alone. A workspace's
# URL alone goes to ~/ws/<group>/<name>, read from its .ws/config; a URL with no workspace in it is refused.
set -uo pipefail
ws=$WS_TOOL/bin/ws
status=0
fail() { echo "   FAIL: $*"; status=1; }
sandbox=$(mktemp -d)
unset WS_TARGET WS_ACTIVE CLAUDE_PROJECT_DIR XDG_DATA_HOME XDG_BIN_HOME XDG_STATE_HOME XDG_CONFIG_HOME WS_DATA \
  BASH_COMPLETION_USER_DIR CLAUDE_CONFIG_DIR WS_GLOBAL_CONFIG
trap 'rm -rf "$sandbox"' EXIT
export GIT_CONFIG_GLOBAL=$sandbox/gitconfig
git config --global user.name ci && git config --global user.email ci@example.com
git config --global init.defaultBranch main
remotes=$sandbox/remotes
mkdir -p "$remotes"
# never the user's systemd: a fake that records its calls, and says no unit is active
export WS_SYSTEMCTL=$sandbox/systemctl
# active and enabled while $sandbox/active exists
printf '#!/bin/sh\necho "$*" >>"%s"\ncase "$*" in *is-active*|*is-enabled*) [ -e "%s" ] || exit 3 ;; esac\n' \
  "$sandbox/systemctl.log" "$sandbox/active" >"$WS_SYSTEMCTL"
chmod +x "$WS_SYSTEMCTL"
# never the user's uv tools: a fake uv that records its calls and makes the two commands uv's install would
export WS_UV=$sandbox/uv
printf '#!/bin/sh\necho "$*" >>"%s"\nfor c in ws claude-metrics; do ln -sfn "%s/bin/$c" "$UV_TOOL_BIN_DIR/$c"; done\n' \
  "$sandbox/uv.log" "$WS_TOOL" >"$WS_UV"
chmod +x "$WS_UV"

# --- the first machine: an instance, a packages workspace with a package, an autoproj workspace with a buildconf ---
export HOME=$sandbox/one WS_HOME=$sandbox/one/ws
mkdir -p "$HOME"
out=$("$ws" bootstrap 2>&1) || fail "ws bootstrap, the machine only: $out"
grep -q 'the machine only' <<<"$out" && [[ -L $HOME/.local/bin/ws && -d $HOME/.local/share/ws/templates ]] ||
  fail "the machine only: the ws link and the templates ($out)"
[[ $(readlink "$HOME/.local/bin/claude-metrics") == "$WS_TOOL/bin/claude-metrics" ]] ||
  fail "the machine only: claude-metrics in ~/.local/bin ($out)"
grep -qx "tool install --quiet --editable $WS_TOOL" "$sandbox/uv.log" ||
  fail "the machine only: ws installed by uv tool install --editable ($(cat "$sandbox/uv.log" 2>/dev/null))"
# without uv: links to the checkout's bin/, and an old link is what uv's install replaces
out=$(HOME=$sandbox/nouv WS_UV=$sandbox/none "$ws" bootstrap 2>&1)
[[ $(readlink "$sandbox/nouv/.local/bin/ws") == "$WS_TOOL/bin/ws" ]] || fail "without uv: the ws link ($out)"
grep -q '^  missing uv: ' <<<"$out" || fail "without uv: says how to install it ($out)"
out=$(HOME=$sandbox/nouv "$ws" bootstrap 2>&1)
grep -q '^  install ws, claude-metrics in ~/.local/bin (uv tool install --editable' <<<"$out" ||
  fail "uv over the links an older bootstrap made ($out)"
[[ -e $HOME/.claude/settings.json || -e $sandbox/systemctl.log ]] && fail "the machine only: telemetry set up ($out)"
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
# the user's settings a link into their dotfiles, the receiver already running (as on a machine set up before)
mkdir -p "$sandbox/dotfiles" "$HOME/.claude" && echo '{"theme": "dark"}' >"$sandbox/dotfiles/settings.json"
ln -s "$sandbox/dotfiles/settings.json" "$HOME/.claude/settings.json" && touch "$sandbox/active"
err=$("$ws" -C sim bootstrap 2>&1 >/dev/null) || fail 'ws -C sim bootstrap on the first machine'
rm "$sandbox/active"
[[ -L $HOME/.claude/settings.json ]] || fail 'telemetry: the settings link replaced by a file'
telemetry=$(python3 -c 'import json, sys; s = json.load(open(sys.argv[1])); e = s["env"]; print(e["CLAUDE_CODE_ENABLE_TELEMETRY"],
  e["OTEL_EXPORTER_OTLP_ENDPOINT"], len(e), s["theme"])' "$sandbox/dotfiles/settings.json" 2>&1)
[[ $telemetry == "1 http://127.0.0.1:4318 5 dark" ]] || fail "telemetry: the variables in the user's settings ($telemetry)"
grep -q 'added to ~/.claude/settings.json' <<<"$err" && grep -q 'env.  OTEL_LOGS_EXPORTER=otlp' <<<"$err" ||
  fail "telemetry: each variable said on stderr ($err)"
grep -q "^--user link $WS_TOOL/lib/claude_metrics/claude-metrics-otel.service" "$sandbox/systemctl.log" &&
  grep -q '^--user enable claude-metrics-otel.service' "$sandbox/systemctl.log" &&
  grep -q '^--user restart claude-metrics-otel.service' "$sandbox/systemctl.log" ||
  fail "telemetry: the service linked, enabled and restarted ($(cat "$sandbox/systemctl.log"))"
if command -v script >/dev/null; then  # on a terminal, the lines are yellow
  rm "$HOME/.config/ws/config" && echo '{}' >"$sandbox/dotfiles/settings.json"
  tty=$(script -qec "$ws -C sim bootstrap" /dev/null 2>&1)
  grep -q $'\033\[33mws config: added to' <<<"$tty" || fail "telemetry: yellow on a terminal ($tty)"
fi
[[ $(git config -f "$HOME/.config/ws/config" metrics.telemetry) == true ]] || fail 'telemetry: metrics.telemetry set'
printf '{"env": {"OTEL_LOGS_EXPORTER": "console"}}\n' >"$HOME/.claude/settings.json"
out=$("$ws" -C sim bootstrap 2>&1)
[[ $(cat "$HOME/.claude/settings.json") == '{"env": {"OTEL_LOGS_EXPORTER": "console"}}' ]] && ! grep -q 'added to' <<<"$out" ||
  fail "telemetry: set up again once metrics.telemetry is set ($out)"
grep -q 'on, but the receiver is not running' <<<"$out" || fail "telemetry: the receiver's state ($out)"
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
[[ $(readlink "$WS_HOME/plans/grp/sim") == ../../grp/sim/plans && $(readlink "$WS_HOME/plans/pk") == ../pk/plans ]] ||
  fail "the instance's links made ($(ls -R "$WS_HOME/plans" 2>&1 | head -5))"
out=$("$ws" -C hub-9 bootstrap 2>&1) || fail "ws bootstrap again: $out"
grep -q '  clone ' <<<"$out" && fail "run again, it clones ($out)"

# --- the settings: the rules added to each workspace found, once, keeping those there; an older ws's variables out --
printf '{"permissions": {"allow": ["Bash(make:*)"]}, "env": {"CLAUDE_CODE_ENABLE_TELEMETRY": "1",
  "OTEL_LOGS_EXPORTER": "otlp", "OTEL_EXPORTER_OTLP_ENDPOINT": "http://h:1"}}\n' >"$WS_HOME/pk/.claude/settings.json"
out=$("$ws" bootstrap 2>&1)
grep -q "add .*pk/.claude/settings.json" <<<"$out" || fail "ws bootstrap does not add the allow rules ($out)"
grep -q "remove .*pk/.claude/settings.json: CLAUDE_CODE_ENABLE_TELEMETRY, OTEL_LOGS_EXPORTER" <<<"$out" ||
  fail "ws bootstrap: an older ws's variables taken out ($out)"
allow=$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))["permissions"]["allow"])' \
  "$WS_HOME/pk/.claude/settings.json")
[[ $allow == "['Bash(make:*)', 'Bash(ws claude:*)']" ]] || fail "ws bootstrap drops the rules already there ($allow)"
env=$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))["env"])' "$WS_HOME/pk/.claude/settings.json")
[[ $env == "{'OTEL_EXPORTER_OTLP_ENDPOINT': 'http://h:1'}" ]] || fail "ws bootstrap: a value of its own kept ($env)"
grep -qE '(add|remove) ' <<<"$("$ws" bootstrap 2>&1)" && fail 'a second ws bootstrap changes the settings again'
printf '{"env": {"CLAUDE_CODE_ENABLE_TELEMETRY": "0", "OTEL_METRICS_EXPORTER": "none"}}\n' \
  >"$WS_HOME/pk/.claude/settings.json"
"$ws" bootstrap >/dev/null 2>&1
env=$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))["env"])' "$WS_HOME/pk/.claude/settings.json")
[[ $env == "{'CLAUDE_CODE_ENABLE_TELEMETRY': '0', 'OTEL_METRICS_EXPORTER': 'none'}" ]] ||
  fail "ws bootstrap: a workspace's opt-out kept ($env)"

# --- a workspace's URL alone, and a URL with no workspace ---------------------------------------------------------
export HOME=$sandbox/three WS_HOME=$sandbox/three/ws
mkdir -p "$HOME"
mkdir -p "$HOME/.claude" && echo '{"env": null}' >"$HOME/.claude/settings.json"
out=$("$ws" bootstrap "$remotes/ws-sim.git" 2>&1) || fail "a bad user settings file ends ws bootstrap ($out)"
grep -q 'is not a JSON object with an env object: nothing set up' <<<"$out" ||
  fail "a bad user settings file: said, and the rest goes on ($out)"
[[ -z $(git config -f "$HOME/.config/ws/config" --get metrics.telemetry 2>/dev/null) ]] ||
  fail 'a bad user settings file: metrics.telemetry written'
printf '{"env": {"CLAUDE_CODE_ENABLE_TELEMETRY": "0"}}\n' >"$HOME/.claude/settings.json"
: >"$sandbox/systemctl.log"
out=$("$ws" -C sim bootstrap 2>&1) || fail "ws -C sim bootstrap: $out"
[[ $(cat "$HOME/.claude/settings.json") == '{"env": {"CLAUDE_CODE_ENABLE_TELEMETRY": "0"}}' ]] &&
  ! grep -q -- '--user link\|enable' "$sandbox/systemctl.log" && grep -q 'ok      off (CLAUDE_CODE_ENABLE_TELEMETRY' <<<"$out" ||
  fail "telemetry set up although Claude Code's settings turn it off ($out)"
[[ -z $(git config -f "$HOME/.config/ws/config" --get metrics.telemetry 2>/dev/null) ]] ||
  fail 'telemetry off in Claude Code: metrics.telemetry written'
rm "$HOME/.claude/settings.json"
out=$("$ws" config --global metrics.telemetry no 2>&1)
grep -q 'claude-metrics-otel.service: not set up' <<<"$out" && ! grep -q -- '--user disable' "$sandbox/systemctl.log" ||
  fail "metrics.telemetry false: a receiver never set up left alone ($out)"
out=$("$ws" -C sim bootstrap 2>&1)
[[ -e $HOME/.claude/settings.json ]] && fail "telemetry set up although metrics.telemetry is false ($out)"
grep -q 'ok      off (metrics.telemetry is false)' <<<"$out" || fail "telemetry: off said ($out)"
[[ -f $WS_HOME/grp/sim/.ws/config && -f $WS_HOME/grp/sim/autoproj/manifest ]] ||
  fail "a workspace into ~/ws/<group>/<name>, with its source ($out)"
"$ws" bootstrap "$remotes/conf.git" >/dev/null 2>&1 && fail 'a URL with no workspace accepted'
[[ -z $(find "$WS_HOME" -maxdepth 1 -name '.bootstrap.*') ]] || fail 'the staging folder left after a refusal'
((status)) || echo '   ws bootstrap: the machine, an instance on a new machine (same tree minus the packages), a workspace alone checked'
exit $status
