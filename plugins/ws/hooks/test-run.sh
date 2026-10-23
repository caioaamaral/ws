#!/usr/bin/env bash
# run.sh in a sandbox: nothing outside a workspace; the program found on PATH, in $XDG_BIN_HOME and in ~/.local/bin;
# a missing program warns once with --warn (a systemMessage) and is quiet without it; the program's failure exits 0.
set -uo pipefail
here=$(cd "$(dirname "$0")" && pwd)
sandbox=$(mktemp -d)
trap 'rm -rf "$sandbox"' EXIT
status=0
fail() { echo "run.sh: $*"; status=1; }
mkdir -p "$sandbox/w/.ws" "$sandbox/plain" "$sandbox/home/.local/bin" "$sandbox/xdg" "$sandbox/path"
touch "$sandbox/w/.ws/config"
tool() { printf '#!/bin/sh\necho "%s $*"; exit %s\n' "$2" "${3:-0}" >"$1/ws"; chmod +x "$1/ws"; }
run() {  # run <project> [VAR=value...] -- <run.sh args>
  local project=$1; shift
  local vars=()
  while [[ $1 != -- ]]; do vars+=("$1"); shift; done
  shift
  env -i HOME="$sandbox/home" PATH=/usr/bin:/bin CLAUDE_PROJECT_DIR="$sandbox/$project" "${vars[@]}" \
    sh "$here/run.sh" "$@"
}

[[ -z $(run plain -- --warn ws x) ]] || fail 'outside a workspace: nothing'
out=$(run w -- --warn ws x)
grep -q '"systemMessage": "ws plugin: ws is not on PATH' <<<"$out" || fail "missing with --warn: a systemMessage ($out)"
python3 -c 'import json, sys; json.loads(sys.argv[1])' "$out" || fail "the warning is not JSON ($out)"
[[ -z $(run w -- ws x) ]] || fail 'missing without --warn: quiet'
grep -q "$sandbox/xdg or $sandbox/home/.local/bin" <<<"$(run w XDG_BIN_HOME="$sandbox/xdg" -- --warn ws x)" ||
  fail 'the warning names $XDG_BIN_HOME and ~/.local/bin'

tool "$sandbox/home/.local/bin" local
[[ $(run w -- ws x) == 'local x' ]] || fail 'found in ~/.local/bin'
tool "$sandbox/xdg" xdg
[[ $(run w XDG_BIN_HOME="$sandbox/xdg" -- ws x) == 'xdg x' ]] || fail '$XDG_BIN_HOME before ~/.local/bin'
tool "$sandbox/path" path
[[ $(run w PATH="$sandbox/path:/usr/bin:/bin" XDG_BIN_HOME="$sandbox/xdg" -- ws x) == 'path x' ]] ||
  fail 'PATH first'
tool "$sandbox/home/.local/bin" failing 3
rm "$sandbox/xdg/ws"
run w -- ws x >/dev/null; [[ $? == 0 ]] || fail "the program's failure exits 0"
((status)) || echo "run.sh: outside a workspace, PATH, \$XDG_BIN_HOME, ~/.local/bin, the warning, a failing program checked"
exit $status
