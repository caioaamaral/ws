"""ws ci: run the checks of the workspace and of the ws package.

Usage: ws ci [--all | --list | --live | --tooling | --since <file> | <job>...]
The workspace is the active one (or ws -C <name> ci); --tooling checks the ws package alone. See ci/README.md.

The jobs come in layers, each a ci/ folder holding jobs/ and triggers: the tool's, then the instance's (the instance
that lists the workspace), then the workspace's own. This command finds them and hands them to the runner as
WS_CI_LAYERS, so that the runner only reads folders it is given.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from ..context import Context
from ..workspace import Workspace, Workspaces


def own_ci(workspace: Workspace) -> Path | None:
    """A workspace's ci/ folder, when it is the workspace's own: a ci/ reached through a link (the instance's old
    link into the tool, a package's ci/) is never a layer."""
    ci = workspace.root / 'ci'
    if not ci.is_dir() or Path(os.path.realpath(ci)) != Path(os.path.realpath(workspace.root)) / 'ci':
        return None
    return ci


def instance_of(context: Context, workspace: Workspace) -> Workspace | None:
    """The instance that lists the workspace ([workspace "<name>"] path), unless the workspace is isolated."""
    instance = Workspaces(context).instance()
    if instance is None or not instance.is_instance or instance == workspace or workspace.isolated:
        return None
    for _, path, _ in instance.listed():
        if path and Path(os.path.realpath(instance.root / path)) == workspace.root:
            return instance
    return None


def layers(context: Context, workspace: Workspace | None) -> list[Path]:
    """The ci/ folders to run, the most general first: the tool's, the instance's, the workspace's own."""
    found = [context.tool / 'ci']
    if workspace is None:
        return found
    instance = instance_of(context, workspace)
    for owner in (instance, workspace):
        ci = own_ci(owner) if owner is not None else None
        if ci is not None and ci not in found:
            found.append(ci)
    return found


def target(args: list[str]) -> tuple[bool, str | None]:
    """--tooling and the workspace -C/--ws names in the runner's arguments, read as ci/run reads them: an option's
    value is skipped, and the last -C wins."""
    tooling, named = False, None
    rest = iter(args)
    for arg in rest:
        if arg == '--tooling':
            tooling = True
        elif arg in ('-C', '--ws'):
            named = next(rest, None)
        elif arg == '--since':
            next(rest, None)
    return tooling, named


def _wanted(context: Context, args: list[str]) -> tuple[Workspace | None, bool]:
    """The workspace under test, as the runner resolves it: -C/--ws in the arguments, else ws -C, else the active
    one; None with --tooling. The second value is False when there is none, which the runner then says."""
    tooling, named = target(args)
    if tooling:
        return None, True
    search = Workspaces(context)
    if named is not None:
        found = search.find(named)
        return found, found is not None
    resolved = search.resolve()
    return (resolved.workspace, True) if resolved else (None, False)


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
    workspace, found = _wanted(context, args)
    if found:   # else the runner finds no workspace either, and says so
        env['WS_CI_LAYERS'] = ':'.join(str(layer) for layer in layers(context, workspace))
    sys.stdout.flush()
    os.execve(str(runner), [str(runner), *args], env)
    return 127  # not reached
