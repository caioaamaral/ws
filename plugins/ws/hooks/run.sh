#!/bin/sh
# run.sh [--warn] <program> [args...]: one hook of the ws plugin. In a workspace (a .ws/config in $CLAUDE_PROJECT_DIR)
# it runs <program> (ws or claude-metrics) from PATH, else from $XDG_BIN_HOME or ~/.local/bin, where ws bootstrap
# installs them; outside one it does nothing. A failure of the program never fails the session.
# When the program is in none of them, --warn (given by one SessionStart hook per program) says so to the user as a
# systemMessage, once per session; the other hooks stay quiet rather than repeat it on every event.
warn=0
if [ "${1:-}" = --warn ]; then warn=1; shift; fi
[ -f "$CLAUDE_PROJECT_DIR/.ws/config" ] || exit 0
PATH="$PATH${XDG_BIN_HOME:+:$XDG_BIN_HOME}:$HOME/.local/bin"
if ! command -v "$1" >/dev/null 2>&1; then
  if [ "$warn" = 1 ]; then
    printf '{"systemMessage": "ws plugin: %s is not on PATH nor in %s, so its hooks are off: run ws bootstrap, or add the folder it installed %s into to PATH"}\n' \
      "$1" "${XDG_BIN_HOME:+$XDG_BIN_HOME or }$HOME/.local/bin" "$1"
  fi
  exit 0
fi
"$@" || true
