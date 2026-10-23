"""ws ci: run the checks of the workspace and of the ws package.

Usage: ws ci [--all | --list | --live | --tooling | --since <file> | <job>...]
The workspace is the active one (or ws -C <name> ci); --tooling checks the ws package alone. See ci/README.md.
"""
from __future__ import annotations

import os
import sys

from ..context import Context


def main(context: Context, args: list[str]) -> int:
    runner = context.tool / 'ci' / 'run'
    if not os.access(runner, os.X_OK):
        # ws runs from its checkout: installed without --editable, it has no ci/ and no bash commands
        print(f'ws ci: {runner} is missing: ws must run from its clone (ws bootstrap installs it with '
              'uv tool install --editable)', file=sys.stderr)
        return 1
    env = dict(context.environ, WS_TOOL=str(context.tool), WS_HOME=str(context.home))
    if context.target is not None:
        env['WS_TARGET'] = context.target
    sys.stdout.flush()
    os.execve(str(runner), [str(runner), *args], env)
    return 127  # not reached
