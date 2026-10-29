# wcd [<workspace>] [<folder>]: cd to a workspace's root, or a folder in it; without a workspace, the active one.
wcd() {
  local root=
  if [ $# -ge 2 ] || { [ $# -eq 1 ] && root=$(ws -C "$1" config workspace.root 2>/dev/null); }; then
    [ -n "$root" ] || root=$(ws -C "$1" config workspace.root) || return
    shift
  elif [ -n "${WS_ACTIVE-}" ]; then
    root=$WS_ACTIVE
  else
    echo "wcd: no active workspace; name one (see: ws ls)" >&2; return 2
  fi
  cd "$root${1:+/$1}"
}
