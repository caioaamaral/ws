"""The entry point of `ws`: the options before the command, `help`, the removed commands, and the dispatch.

Usage: ws [-C <workspace>] [-q|-v] <command> [args...]

A shell has at most one active workspace (`ws activate <name>` opens a shell in it), and workspace commands act on
it: the workspace named by -C (a name or a path, like git -C), else $WS_ACTIVE, else $CLAUDE_PROJECT_DIR when it
holds .ws/config. A command written in Python (ws.commands) runs in this process; any other is the executable
lib/ws/ws-<command>, run with WS_TOOL, WS_HOME, WS_TARGET (-C) and WS_COMMAND exported, as before the port.
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

from .commands import COMMANDS
from .config import ConfigError
from .context import Context
from .workspace import NoWorkspace, Workspaces

# ws.console (and logging, dataclasses) load only for a command written in Python: the hooks run `ws claude`, still
# a script, on every prompt, and each import there is paid by every prompt.

ANYWHERE = ['ls', 'activate', 'exec', 'workspace', 'bootstrap', 'document', 'ide', 'config', 'help']
IN_WORKSPACE = ['deactivate', 'claude', 'manifest', 'package', 'status', 'config', 'housekeeping', 'ci', 'ide']

REMOVED = {
    'init': "removed: nothing goes in ~/.bashrc any more; 'ws bootstrap' installs ws and its completion",
    'cd': "removed: use wcd [<name>] [<folder>] (defined in activated shells; 'ws activate --print-wcd' prints it)",
    'new': "renamed: use 'ws workspace new <name> --kind <kind> [--group <group>]'",
    'setup': "folded into 'ws bootstrap' (the machine, then a workspace); 'ws setup wcd' is 'ws activate --print-wcd'",
    'update': "removed: update sources with aup or unreal-dev vcs update; check the layout with 'ws housekeeping'",
    'test': "renamed: use 'ws ci'",
    'lint': "removed: use lint-markdown or lint-mermaid ('ws bootstrap' links them)",
    'mermaid': "removed: use lint-mermaid or render-mermaid ('ws bootstrap' links them)",
    'packages': "renamed: use 'ws manifest'",
    'enter': "removed: use 'ws activate <name>'",
    'root': "removed: use 'ws config workspace.root' (another workspace: ws -C <name> config workspace.root)",
}

PROG = 'ws'


class Usage(Exception):
    """A wrong use of the command line: the message is printed as it is, and ws exits 2."""


def lib_dir(context: Context) -> Path:
    return context.tool / 'lib' / 'ws'


def script(context: Context, command: str) -> Path:
    return lib_dir(context) / f'ws-{command}'


def exists(context: Context, command: str) -> bool:
    return command == 'help' or command in COMMANDS or os.access(script(context, command), os.X_OK)


def summary(context: Context, command: str) -> str:
    if command == 'help':
        return 'this help'
    if command in COMMANDS:
        return COMMANDS[command][1]
    try:
        with open(script(context, command), encoding='utf-8') as file:
            file.readline()
            second = file.readline().rstrip('\n')
    except OSError:
        return ''
    return second[len('# ws: '):] if second.startswith('# ws: ') else ''


def print_commands(context: Context, *names: str) -> list[str]:
    return [f'  {name:<13} {summary(context, name)}' for name in names if exists(context, name)]


def usage(context: Context) -> list[str]:
    lines: list[str] = []
    resolved = Workspaces(context).resolve()
    if resolved:
        workspace = resolved.workspace
        lines += [f'{workspace.name} ({workspace.kind}) at {context.shown(workspace.root)}', '']
    lines += [f'usage: {PROG} [-C <workspace>] [-q|-v] <command> [args...]', '', 'commands:']
    lines += print_commands(context, 'ls', 'activate', 'exec', 'workspace', 'bootstrap')
    if resolved:
        lines += print_commands(context, 'deactivate', 'claude', 'manifest', 'package', 'status', 'config',
                                'housekeeping', 'ci', 'ide', 'help')
    else:
        lines.append(f'  {"config":<13} --global: the settings of ws itself (~/.config/ws/config)')
        lines.append(f'  {"ide <name>":<13} {summary(context, "ide")}')
        lines += print_commands(context, 'help')
        inside = ', '.join(name for name in IN_WORKSPACE if exists(context, name))
        lines += ['', f'in a workspace (ws activate <name>, or -C <name>): {inside}']
    lines += ['', f"Run '{PROG} <command> --help' for a command's options."]
    return lines


def parse_options(argv: list[str]) -> tuple[str | None, int, list[str]]:
    """The options before the command: (-C's value, verbosity, the rest)."""
    target, verbosity, args = None, 0, list(argv)
    while args:
        first = args[0]
        if first == '-C':
            if len(args) < 2 or not args[1]:
                raise Usage(f'{PROG}: -C needs a workspace (a name or a path)')
            target, args = args[1], args[2:]
        elif first.startswith('-C'):
            target, args = first[2:], args[1:]
        elif first in ('-q', '--quiet'):
            verbosity, args = -1, args[1:]
        elif first in ('-v', '--verbose'):
            verbosity, args = 1, args[1:]
        else:
            break
    return target, verbosity, args


def run_script(context: Context, command: str, args: list[str], target_root: str | None) -> int:
    """Run lib/ws/ws-<command> as before the port: a Python script in this process, any other with exec."""
    path = script(context, command)
    os.environ['WS_TOOL'] = str(context.tool)
    os.environ['WS_HOME'] = str(context.home)
    os.environ['WS_COMMAND'] = command
    if target_root is not None:
        os.environ['WS_TARGET'] = target_root
    with open(path, 'rb') as file:
        first = file.readline()
    if b'python' in first:
        # One interpreter for the dispatcher and the script: the hooks run `ws claude` on every prompt.
        import runpy
        sys.argv = [str(path), *args]
        sys.path.insert(0, str(path.parent.parent))
        try:
            runpy.run_path(str(path), run_name='__main__')
        except SystemExit as stop:
            if stop.code is None or isinstance(stop.code, int):
                return stop.code or 0
            print(stop.code, file=sys.stderr)
            return 1
        return 0
    sys.stdout.flush()
    sys.stderr.flush()
    os.execv(str(path), [str(path), *args])
    return 127  # not reached


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    command = ''
    try:
        target, verbosity, args = parse_options(argv)
        context = Context.from_environ()
        target_root = None
        if target is not None:
            found = Workspaces(context).find(target)
            if found is None:
                raise Usage(f"{PROG}: no workspace '{target}' (see: {PROG} ls)")
            target_root = str(found.root)
            context = Context.from_environ(target=target_root)
        command = args[0] if args else 'help'
        rest = args[1:]
        if command in ('help', '-h', '--help'):
            print('\n'.join(usage(context)))
            return 0
        if command in REMOVED:
            raise Usage(f'{PROG} {command}: {REMOVED[command]}')
        if not re.fullmatch(r'[a-z][a-z0-9-]*', command) or not exists(context, command):
            raise Usage(f"{PROG}: no command '{command}' (see: {PROG} help)")
        if command in COMMANDS:
            import importlib
            from . import console
            console.setup(command, verbosity, environ=context.environ)
            module = importlib.import_module(COMMANDS[command][0])
            return module.main(context, rest)
        return run_script(context, command, rest, target_root)
    except Usage as error:
        print(error, file=sys.stderr)
        return 2
    except NoWorkspace as error:
        print(error, file=sys.stderr)
        return 2
    except ConfigError as error:
        print(f'{PROG} {command}: {error}' if command else f'{PROG}: {error}', file=sys.stderr)
        return error.code
    except KeyboardInterrupt:
        return 130
    except BrokenPipeError:
        try:
            sys.stdout = open(os.devnull, 'w')
        except OSError:
            pass
        return 141


def run() -> None:
    """The console script: `ws` installed by uv, and bin/ws."""
    sys.exit(main())
