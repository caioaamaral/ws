"""ws deactivate: leave the activated shell (exit, Ctrl-D).

Usage: ws deactivate
In a shell opened by `ws activate`, deactivate (or `ws deactivate`) is a shell function that leaves the shell; the
workspace's environment goes with it. Run as a command (from a script, say), it cannot leave the caller's shell, so
it only says so.
"""
from __future__ import annotations

import logging

from .. import console
from ..context import Context

log = logging.getLogger('ws.commands.deactivate')
HELP = __doc__.split('\n', 2)[2].rstrip('\n')


def main(context: Context, args: list[str]) -> int:
    if args[:1] in (['-h'], ['--help']):
        console.out(HELP)
        return 0
    if not context.environ.get('WS_ACTIVE'):
        log.error('no active workspace in this shell')
        return 2
    console.out('ws deactivate: leave the shell: exit')
    return 1
