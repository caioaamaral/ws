"""ws ls: list the workspaces (found through ws.search, default ~/ws/ itself, ~/ws/*/ and ~/ws/*/*/).

Usage: ws ls
ACTIVE marks the workspace whose environment the current shell runs in (`ws activate`, `ws exec`: $WS_ACTIVE).
"""
from __future__ import annotations

from .. import console
from ..context import Context
from ..workspace import Workspace, Workspaces

HELP = __doc__.split('\n', 2)[2].rstrip('\n')


def rows(context: Context) -> list[tuple[str, str, str, str, str]]:
    workspaces = Workspaces(context)
    active = workspaces.active()
    found: list[Workspace] = workspaces.all()
    return [(workspace.name, workspace.kind, workspace.group or '-', context.shown(workspace.root),
             'yes' if active is not None and workspace.root == active.root else '') for workspace in found]


def main(context: Context, args: list[str]) -> int:
    if args[:1] in (['-h'], ['--help']):
        console.out(HELP)
        return 0
    console.out(*console.table([('NAME', 'KIND', 'GROUP', 'PATH', 'ACTIVE'), *rows(context)]))
    return 0
