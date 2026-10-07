# shellcheck shell=bash
# Shared helpers of the ws commands; source it from bash (it sets no shell options).
#
#   ws_conf <root> <key>       a key of <root>/.ws/config (git config -f ... --get); empty when unset
#   ws_is_workspace <dir>      true when <dir> holds .ws/config
#   ws_search_globs            the folders searched for workspaces (ws.search of the global config, one per line)
#   ws_list                    every workspace root, one per line
#   ws_find <name-or-path>     prints a workspace root: a path holding .ws/config, else the workspace of that name
#   ws_resolve                 prints the target workspace root: WS_TARGET (ws -C), else WS_ACTIVE, else
#                              CLAUDE_PROJECT_DIR when it holds .ws/config; fails when none
#   ws_require [<cmd>]         sets WS_TARGET (not exported) from ws_resolve, or fails with the "no active workspace" line
#   ws_base_env_save/_restore  the environment from before any workspace, for `ws activate` (below)
#   ws_wcd_function <ws>       prints the wcd shell function
#
# A folder is a workspace iff it holds .ws/config (git-config format: workspace.name, workspace.kind,
# workspace.group). WS_TOOL is where the tool's files are (bin/, lib/, scripts/, ci/, templates/, plugins/); WS_HOME
# (default ~/ws) is where the workspaces are, searched by default (<WS_HOME>/*/ and <WS_HOME>/*/*/). The global config
# is ${XDG_CONFIG_HOME:-~/.config}/ws/config.

WS_TOOL=${WS_TOOL:-$(dirname "$(dirname "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")")")}
WS_HOME=${WS_HOME:-$HOME/ws}
WS_GLOBAL_CONFIG=${WS_GLOBAL_CONFIG:-${XDG_CONFIG_HOME:-$HOME/.config}/ws/config}

ws_is_workspace() {
  [[ -f $1/.ws/config ]]
}

ws_conf() {
  [[ -f $1/.ws/config ]] || return 0
  git config -f "$1/.ws/config" --get "$2" 2>/dev/null || true
}

ws_search_globs() {
  local globs
  globs=$(git config -f "$WS_GLOBAL_CONFIG" --get-all ws.search 2>/dev/null || true)
  if [[ -z $globs ]]; then
    printf '%s\n' "$WS_HOME/*/" "$WS_HOME/*/*/"
  else
    printf '%s\n' "$globs" | sed "s|^~/|$HOME/|; s|^~\$|$HOME|"
  fi
}

ws_list() {
  local glob dir seen=$'\n'
  while IFS= read -r glob; do
    [[ -n $glob ]] || continue
    # shellcheck disable=SC2086  # the glob is meant to expand
    for dir in $glob; do
      dir=${dir%/}
      [[ -d $dir ]] && ws_is_workspace "$dir" || continue
      dir=$(readlink -f "$dir")
      [[ $seen == *$'\n'"$dir"$'\n'* ]] && continue
      seen+="$dir"$'\n'
      echo "$dir"
    done
  done < <(ws_search_globs)
}

ws_find() {
  local arg=${1:-} root
  [[ -n $arg ]] || return 1
  if [[ $arg == */* || $arg == . || $arg == .. || $arg == '~'* ]]; then
    arg=${arg/#\~/$HOME}
    if [[ -d $arg ]] && ws_is_workspace "$arg"; then readlink -f "$arg"; return 0; fi
    return 1
  fi
  while IFS= read -r root; do
    if [[ $(ws_conf "$root" workspace.name) == "$arg" ]]; then echo "$root"; return 0; fi
  done < <(ws_list)
  if [[ -d $arg ]] && ws_is_workspace "$arg"; then readlink -f "$arg"; return 0; fi
  return 1
}

ws_holding() {  # ws_holding <path>: the deepest workspace that holds the path (its root, or a file or folder in it)
  local dir=${1/#\~/$HOME}
  dir=$(readlink -f "$dir") && [[ -e $dir ]] || return 1
  [[ -d $dir ]] || dir=$(dirname "$dir")
  while :; do
    if ws_is_workspace "$dir"; then echo "$dir"; return 0; fi
    [[ $dir == / ]] && return 1
    dir=$(dirname "$dir")
  done
}

ws_resolve() {
  local dir
  for dir in "${WS_TARGET:-}" "${WS_ACTIVE:-}" "${CLAUDE_PROJECT_DIR:-}"; do
    if [[ -n $dir && -d $dir ]] && ws_is_workspace "$dir"; then readlink -f "$dir"; return 0; fi
  done
  return 1
}

ws_require() {
  local cmd=${1:-${WS_COMMAND:-$(basename "$0")}}
  cmd=${cmd#ws-}
  if WS_TARGET=$(ws_resolve); then return 0; fi
  unset WS_TARGET
  echo "ws $cmd: no active workspace (ws activate <name>, or ws -C <name> $cmd ...)" >&2
  return 2
}

# The environment from before any workspace: the first `ws activate` saves it (WS_BASE_ENV, a file of NUL-separated
# NAME=value, mode 600); a later `ws activate` from that shell starts from it again, so the previous
# workspace's env.sh (PATH, LD_LIBRARY_PATH, AMENT_PREFIX_PATH...) does not leak into the next one.
_WS_BASE_SKIP='^(SHLVL|PWD|OLDPWD|_|WS_BASE_ENV|WS_BASE_RESTORED)='

ws_base_env_restore() {  # ws_base_env_restore <command> [args...]: re-exec it in the saved environment, once
  [[ -n ${WS_BASE_ENV:-} && -f $WS_BASE_ENV && -z ${WS_BASE_RESTORED:-} ]] || return 0
  local vars=()
  mapfile -d '' vars <"$WS_BASE_ENV"
  exec env -i "${vars[@]}" WS_BASE_ENV="$WS_BASE_ENV" WS_BASE_RESTORED=1 SHLVL=$((${SHLVL:-1} - 1)) "$@"
}

ws_base_env_save() {  # saves this environment once (call it with the workspace variables cleared); sets WS_BASE_ENV
  unset WS_BASE_RESTORED
  if [[ -n ${WS_BASE_ENV:-} && -f $WS_BASE_ENV ]]; then export WS_BASE_ENV; return 0; fi
  WS_BASE_ENV=$(mktemp "${XDG_RUNTIME_DIR:-${TMPDIR:-/tmp}}/ws-base-env.XXXXXX")
  env -0 | grep -zvE "$_WS_BASE_SKIP" >"$WS_BASE_ENV" || true
  export WS_BASE_ENV
}

ws_wcd_function() {  # ws_wcd_function <ws command>: prints the definition of wcd, calling that ws
  local ws=$1
  cat <<EOF
# wcd [<workspace>] [<folder>]: cd to a workspace's root, or a folder in it; without a workspace, the active one.
wcd() {
  local root=
  if [ \$# -ge 2 ] || { [ \$# -eq 1 ] && root=\$($ws -C "\$1" config workspace.root 2>/dev/null); }; then
    [ -n "\$root" ] || root=\$($ws -C "\$1" config workspace.root) || return
    shift
  elif [ -n "\${WS_ACTIVE-}" ]; then
    root=\$WS_ACTIVE
  else
    echo "wcd: no active workspace; name one (see: ws ls)" >&2; return 2
  fi
  cd "\$root\${1:+/\$1}"
}
EOF
}
