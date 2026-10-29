#!/usr/bin/env bash
# The workspace's .claude/settings.json: valid JSON, every hook command exists and is executable, and no allow rule
# has a wildcard before the rest of the command (it would also approve options inserted there: ADR 0001, the git
# permissions hook). The ws plugin's hooks/hooks.json: valid JSON, every hook command exists and is executable. The
# checks are ws.claude.settings.check(), run from this checkout's lib/ (-P: not from the current folder); the caller's
# PYTHONPATH goes, as in ci/lib/specs.sh.
set -uo pipefail
env -u PYTHONPATH PYTHONPATH="$WS_TOOL/lib" python3 -P -m ws.claude.settings check "$WS_ROOT" "$WS_TOOL/plugins/ws" \
  "$WS_TOOL"
