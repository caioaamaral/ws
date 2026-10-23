"""ws config: read or change settings: the workspace's (.ws/config) or, with --global, those of ws itself.

Usage: ws config [--local|--global] [<option>] [<key> [<value>]]
Reads and writes git's config format itself, with git config's options: <key> or --get <key>, --get-all,
--get-regexp, --list (-l) with --name-only, --null (-z) and --show-origin, <key> <value> to set, --add, --unset,
--unset-all, --edit (-e). --local, the default, is the active workspace's .ws/config (or -C <workspace>); --global
is ~/.config/ws/config. Keys: workspace.name, workspace.kind, workspace.group, unreal-dev.sources (local); ws.search
(global, several values allowed: globs where workspaces are found), metrics.telemetry (global: true once ws
bootstrap set up claude-metrics' telemetry, false to never set it up; local: false keeps the workspace's sessions out
of the receiver).
Computed, read-only keys (local): workspace.root (the folder holding .ws/config) and workspace.active (true when
it is the active workspace of this shell); they answer reads and appear in --list.
"""
from __future__ import annotations

import logging
import os
import re
import shlex
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from .. import console
from ..config import ConfigError, ConfigFile, canonical
from ..context import Context
from ..workspace import Workspace, Workspaces

log = logging.getLogger('ws.commands.config')
HELP = __doc__.split('\n', 2)[2].rstrip('\n')
COMPUTED = ('workspace.root', 'workspace.active')
ACTIONS = {'--get': 'get', '--get-all': 'get-all', '--get-regexp': 'get-regexp', '-l': 'list', '--list': 'list',
           '--add': 'add', '--unset': 'unset', '--unset-all': 'unset-all', '-e': 'edit', '--edit': 'edit'}
NOT_FOR_WS = ('--system', '--worktree', '--file', '-f', '--blob')


@dataclass
class Request:
    scope: str = 'local'
    action: str | None = None
    name_only: bool = False
    null: bool = False
    origin: bool = False
    args: list[str] = field(default_factory=list)


class Refused(Exception):
    def __init__(self, message: str, code: int = 2):
        super().__init__(message)
        self.code = code


def parse(argv: list[str]) -> Request:
    request = Request()
    for arg in argv:
        if arg in ('--global', '--local'):
            request.scope = arg[2:]
        elif arg in NOT_FOR_WS or arg.startswith(('--file=', '--blob=')):
            raise Refused(f'{arg} is not for ws; use --local (the workspace) or --global (~/.config/ws/config)')
        elif arg in ACTIONS:
            if request.action is not None:
                raise Refused('only one action at a time')
            request.action = ACTIONS[arg]
        elif arg == '--name-only':
            request.name_only = True
        elif arg in ('-z', '--null'):
            request.null = True
        elif arg in ('--show-origin', '--show-scope'):
            request.origin = True
        elif arg.startswith('-') and arg != '-':
            raise Refused(f'option {arg} is not supported')
        else:
            request.args.append(arg)
    if request.action is None:
        request.action = {0: None, 1: 'get', 2: 'set'}.get(len(request.args), 'set')
    if request.action is None:
        raise Refused('usage: ws config [--local|--global] [<option>] [<key> [<value>]] (see: ws config --help)')
    return request


def computed(context: Context, workspace: Workspace, name: str) -> str:
    if name == 'workspace.root':
        return str(workspace.root)
    active = Workspaces(context).active()
    return 'true' if active is not None and active.root == workspace.root else 'false'


def is_computed(name: str) -> bool:
    try:
        return canonical(name) in COMPUTED
    except ConfigError:
        return False


def with_origin(text: str, request: Request, origin: str) -> str:
    if not request.origin:
        return text
    # git separates a file's origin with a NUL under -z; the computed keys keep their tab, as they always had
    return f'{origin}\0{text}' if request.null and origin != 'computed' else f'{origin}\t{text}'


def entry_line(name: str, value: str | None, request: Request, origin: str, separator: str = '=') -> str:
    """One key as --list (separator `=`) or --get-regexp (a space) prints it; -z puts a newline between."""
    if request.name_only or value is None:
        text = name
    else:
        text = f'{name}\n{value}' if request.null else f'{name}{separator}{value}'
    return with_origin(text, request, origin)


def pattern(text: str, what: str) -> re.Pattern:
    try:
        return re.compile(text)
    except re.error as error:
        raise Refused(f'invalid {what}: {text}', code=6) from error


def matching(values: list[str | None], request: Request) -> list[str | None]:
    """The values a --get or --get-all keeps: all, or those matching the value pattern after the key."""
    if len(request.args) < 2:
        return values
    regex = pattern(request.args[1], 'pattern')
    return [value for value in values if regex.search(value or '')]


def emit(lines: list[str], request: Request) -> None:
    if request.null:
        sys.stdout.write(''.join(line + '\0' for line in lines))
    else:
        console.out(*lines)


def need(request: Request, low: int, high: int) -> None:
    if not low <= len(request.args) <= high:
        raise Refused(f'wrong number of arguments for --{request.action}')


def git_editor(context: Context) -> str | None:
    """core.editor of the user's git config, read as git would: ~/.gitconfig over $XDG_CONFIG_HOME/git/config."""
    config_home = context.environ.get('XDG_CONFIG_HOME') or str(context.user_home / '.config')
    editor = None
    for path in (Path(config_home) / 'git' / 'config', context.user_home / '.gitconfig'):
        editor = ConfigFile(path, strict=False).get('core.editor') or editor
    return editor


def edit(context: Context, file: Path) -> int:
    """The editor git config --edit would start: GIT_EDITOR, core.editor, VISUAL, EDITOR, then vi."""
    file.parent.mkdir(parents=True, exist_ok=True)
    file.touch(exist_ok=True)
    env = context.environ
    editor = env.get('GIT_EDITOR') or git_editor(context) or env.get('VISUAL') or env.get('EDITOR') or 'vi'
    return subprocess.call([*shlex.split(editor), str(file)])


def act(context: Context, request: Request, file: ConfigFile, workspace: Workspace | None) -> int:
    action, args = request.action, request.args
    origin = f'file:{file.path}'
    if workspace is not None:
        if action in ('get', 'get-all') and len(args) == 1 and is_computed(args[0]):
            console.out(computed(context, workspace, canonical(args[0])))
            return 0
        if action not in ('get', 'get-all', 'get-regexp', 'list'):
            for arg in args[:1]:
                if is_computed(arg):
                    raise Refused(f'{arg} is computed (read-only)')
    if action == 'list':
        need(request, 0, 0)
        lines = [entry_line(name, value, request, origin) for name, value in file.items()]
        if workspace is not None:
            lines += [entry_line(name, computed(context, workspace, name), request, 'computed') for name in COMPUTED]
        emit(lines, request)
        return 0
    if action in ('get', 'get-all'):
        need(request, 1, 2)
        values = matching(file.get_all(args[0]), request)
        if not values:
            return 1
        if action == 'get':
            values = values[-1:]
        # a bare key (`\tflag`) prints as an empty line, as git does
        emit([with_origin(value or '', request, origin) for value in values], request)
        return 0
    if action == 'get-regexp':
        need(request, 1, 2)
        regex = pattern(args[0], 'key pattern')
        found = [(name, value) for name, value in file.items() if regex.search(name)]
        if len(args) > 1:
            value_regex = pattern(args[1], 'pattern')
            found = [(name, value) for name, value in found if value_regex.search(value or '')]
        if not found:
            return 1
        emit([entry_line(name, value, request, origin, ' ') for name, value in found], request)
        return 0
    if action == 'set':
        need(request, 2, 2)
        file.set(args[0], args[1])
        return 0
    if action == 'add':
        need(request, 2, 2)
        file.add(args[0], args[1])
        return 0
    if action in ('unset', 'unset-all'):
        need(request, 1, 2)
        file.unset(args[0], args[1] if len(args) > 1 else None, every=action == 'unset-all')
        return 0
    if action == 'edit':
        need(request, 0, 0)
        return edit(context, file.path)
    raise Refused(f'unknown action {action}')


def main(context: Context, argv: list[str]) -> int:
    if any(arg in ('-h', '--help') for arg in argv):
        console.out(HELP)
        return 0
    if not [arg for arg in argv if arg not in ('--global', '--local')]:
        print(HELP, file=sys.stderr)
        return 2
    try:
        request = parse(argv)
        if request.scope == 'global':
            file = ConfigFile(context.global_config)
            if request.action == 'list' and not file.exists:
                return 0
            return act(context, request, file, None)
        workspace = Workspaces(context).require('config')
        # read strictly: the search reads a broken file as empty, ws config says what is wrong with it
        return act(context, request, ConfigFile(workspace.root / '.ws' / 'config'), workspace)
    except Refused as error:
        log.error('%s', error)
        return error.code
    except ConfigError as error:
        if error.code == 5 and str(error).startswith('no such key'):
            return 5  # git config --unset of a missing key: silent, exit 5
        log.error('%s', error)
        return error.code
