"""ws exec: run a command in a workspace's environment.

Usage: ws exec <workspace> <command> [args...]
Clears the caller's workspace variables (WS_*, AUTOPROJ_CURRENT_ROOT), sources its env.sh (if any),
exports WS_ACTIVE, WS_ROOT and WS_NAME, then execs the command in the current folder; the exit status is
the command's. Works from any shell, also one where another workspace is active. <workspace> is a name or a path.
For an interactive shell in the workspace, use `ws activate <workspace>`.
"""
from __future__ import annotations

import logging
import os
import sys

from .. import console
from ..context import Context
from ..workspace import Workspace, Workspaces

log = logging.getLogger('ws.commands.exec')
HELP = __doc__.split('\n', 2)[2].rstrip('\n')

# The caller's workspace goes; PATH entries its env.sh added stay (env.sh files only prepend).
CLEARED = ('WS_ROOT', 'WS_ACTIVE', 'WS_NAME', 'WS_TARGET', 'WS_SHELL_ROOT', 'AUTOPROJ_CURRENT_ROOT')

# Sources env.sh (when $1 names one) in bash, which only a shell can do, then replaces itself with the command.
# Without env.sh too: bash's exec reports a command it cannot run (127, 126) and runs a script without a shebang, as
# the bash ws exec did.
SOURCE_THEN_EXEC = ('if [ -n "$1" ]; then set +eu; . "$1" >/dev/null || { echo "ws exec: sourcing $1 failed" >&2; '
                    'exit 1; }; fi; shift; '
                    'export WS_ROOT=$WS_EXEC_ROOT WS_ACTIVE=$WS_EXEC_ROOT WS_NAME=$WS_EXEC_NAME; '
                    'unset WS_EXEC_ROOT WS_EXEC_NAME; exec "$@"')


def environment(context: Context, workspace: Workspace) -> dict[str, str]:
    """The environment the command starts from, before env.sh: the caller's, its workspace variables cleared."""
    env = {key: value for key, value in context.environ.items() if key not in CLEARED}
    env.update(WS_TOOL=str(context.tool), WS_HOME=str(context.home), WS_COMMAND='exec')
    return env


def main(context: Context, args: list[str]) -> int:
    if args[:1] in (['-h'], ['--help']):
        console.out(HELP)
        return 0
    if not args:
        print('Usage: ws exec <workspace> <command> [args...]', file=sys.stderr)
        return 2
    if len(args) < 2:
        log.error('no command (e.g. ws exec %s make)', args[0])
        return 2
    workspace = Workspaces(context).find(args[0])
    if workspace is None:
        log.error("no workspace '%s' (see: ws ls)", args[0])
        return 2
    command = args[1:]
    name = workspace.name or workspace.root.name
    env = environment(context, workspace)
    env_sh = workspace.root / 'env.sh'
    if not env_sh.is_file() and workspace.kind == 'autoproj':
        log.error('%s is missing (bootstrap the workspace first)', env_sh)
        return 1
    source = str(env_sh) if env_sh.is_file() else ''
    env.update(WS_EXEC_ROOT=str(workspace.root), WS_EXEC_NAME=name)
    sys.stdout.flush()
    sys.stderr.flush()
    os.execve('/bin/bash', ['bash', '-c', SOURCE_THEN_EXEC, 'ws-exec', source, *command], env)
    return 127  # not reached
