"""ws activate: open a shell in a workspace (its env.sh loaded, if it has one); from an activated shell, replace it.

Usage: ws activate [--root] [--dry-run] <workspace>
       ws activate --print-wcd
Starts an interactive bash that runs ~/.bashrc, then env.sh (if any), and exports WS_ACTIVE, WS_ROOT and
WS_NAME (the caller's WS_* and AUTOPROJ_CURRENT_ROOT cleared first). It starts in the current folder (--root:
in the workspace root) and defines the shell functions deactivate (leave the shell, like exit or Ctrl-D) and
wcd [<workspace>] [<folder>] (cd to a workspace's root or a folder in it). The prompt gets "(<name>) " in front
unless PS1 already shows WS_NAME or __ws_ps1. In an activated shell, `ws activate <other>` replaces that shell:
shells do not nest. <workspace> is a name, or a path: the deepest workspace holding it, so `ws activate .` works
from any folder inside one. --dry-run checks the workspace and says what it would do.
--print-wcd prints the shell function wcd, for a shell that is not activated (your ~/.bashrc).
"""
from __future__ import annotations

import logging
import os
import re
import secrets
import signal
import string
import sys
from pathlib import Path

from .. import console
from ..context import Context
from ..workspace import Workspace, Workspaces, looks_like_path

log = logging.getLogger('ws.commands.activate')
HELP = __doc__.split('\n', 2)[2].rstrip('\n') + '\n'  # the bash's usage ended with a blank line
SHELL = Path(__file__).resolve().parent.parent / 'shell'
USAGE = 'usage: ws activate [--root] <workspace>   (see: ws ls)'

# The caller's workspace goes before ~/.bashrc runs.
CLEARED = ('WS_ROOT', 'WS_ACTIVE', 'WS_NAME', 'WS_TARGET', 'WS_SHELL_ROOT', 'AUTOPROJ_CURRENT_ROOT', 'WS_COMMAND')

# The environment from before any workspace: the first `ws activate` saves it (WS_BASE_ENV, a file of NUL-separated
# NAME=value, mode 600); a later `ws activate` from that shell starts from it again, so the previous workspace's
# env.sh (PATH, LD_LIBRARY_PATH, AMENT_PREFIX_PATH...) does not leak into the next one. The same file as the bash
# `ws activate` wrote, so a shell either of them opened works with the other.
BASE_SKIP = re.compile(rb'^(SHLVL|PWD|OLDPWD|_|WS_BASE_ENV|WS_BASE_RESTORED)=')


def wcd_function() -> str:
    """The shell function wcd, as `--print-wcd` prints it and the start file defines it."""
    return (SHELL / 'wcd.bash').read_text(encoding='utf-8')


# --- bash's printf %q -----------------------------------------------------------------------------------------------

_BACKSLASHED = set(' !"$&\'()*,;<>?[\\]^`{|}\t\n')
_ANSI_C = {'\a': '\\a', '\b': '\\b', '\x1b': '\\E', '\f': '\\f', '\n': '\\n', '\r': '\\r', '\t': '\\t', '\v': '\\v',
           '\\': '\\\\', "'": "\\'"}


def _printable(char: str) -> bool:
    return char.isprintable() or char == ' '


def bash_quote(text: str) -> str:
    """The text as bash's `printf %q` writes it (in a UTF-8 locale): '' when empty, $'...' when it holds a character
    that does not print, else each special character backslashed (# at the start; ~ at the start or after = or :)."""
    if not text:
        return "''"
    if not all(_printable(char) for char in text):
        return "$'" + ''.join(_ANSI_C.get(char) or (char if _printable(char) else ''.join(
            f'\\{byte:03o}' for byte in char.encode('utf-8', 'surrogateescape'))) for char in text) + "'"
    quoted = []
    for index, char in enumerate(text):
        if char in _BACKSLASHED or (char == '#' and index == 0) or \
                (char == '~' and (index == 0 or text[index - 1] in '=:')):
            quoted.append('\\')
        quoted.append(char)
    return ''.join(quoted)


# --- the environment ------------------------------------------------------------------------------------------------

def read_base_environment(path: str) -> dict[str, str]:
    """The saved environment: its NAME=value entries, in order."""
    saved: dict[str, str] = {}
    with open(path, 'rb') as file:
        for entry in file.read().split(b'\0'):
            name, equals, value = entry.partition(b'=')
            if name and equals:
                saved[os.fsdecode(name)] = os.fsdecode(value)
    return saved


def command_environment(context: Context) -> dict[str, str]:
    """The environment the bash `ws activate` ran in: in an activated shell (WS_BASE_ENV, not restored yet) the
    saved one, as ws_base_env_restore re-ran it, else the caller's with what the dispatcher exported for a script."""
    environ = context.environ
    base = environ.get('WS_BASE_ENV')
    if base and os.path.isfile(base) and not environ.get('WS_BASE_RESTORED'):
        env = read_base_environment(base)
        try:
            level = str(int(environ.get('SHLVL') or 0))  # the caller's: no bash script between, unlike the bash's
        except ValueError:
            level = '0'
        env.update(WS_BASE_ENV=base, WS_BASE_RESTORED='1', SHLVL=level)
        if 'WS_TOOL' in env:
            env['WS_TOOL'] = str(context.tool)  # common.sh set it to its own checkout
        return env
    env = dict(environ)
    env.update(WS_TOOL=str(context.tool), WS_HOME=str(context.home), WS_COMMAND='activate')
    if context.target is not None:
        env['WS_TARGET'] = context.target
    return env


def temporary_file(folder: str, prefix: str) -> str:
    """A new empty file of mode 600, named as `mktemp <folder>/<prefix>.XXXXXX` names it."""
    letters = string.ascii_letters + string.digits
    while True:
        path = os.path.join(folder, f'{prefix}.' + ''.join(secrets.choice(letters) for _ in range(6)))
        try:
            os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
            return path
        except FileExistsError:
            continue


def temporary_folder(env: dict[str, str]) -> str:
    return env.get('XDG_RUNTIME_DIR') or env.get('TMPDIR') or '/tmp'


def save_base_environment(env: dict[str, str]) -> None:
    """Saves env once (call it with the workspace variables cleared), as ws_base_env_save did: WS_BASE_RESTORED
    goes, and WS_BASE_ENV names the file, a new one unless it names one that exists."""
    env.pop('WS_BASE_RESTORED', None)
    if env.get('WS_BASE_ENV') and os.path.isfile(env['WS_BASE_ENV']):
        return
    path = temporary_file(temporary_folder(env), 'ws-base-env')
    entries = (os.fsencode(name) + b'=' + os.fsencode(value) for name, value in env.items())
    with open(path, 'wb') as file:
        file.write(b''.join(entry + b'\0' for entry in entries if not BASE_SKIP.match(entry)))
    env['WS_BASE_ENV'] = path


# --- the start file -------------------------------------------------------------------------------------------------

def start_file(rcfile: str, root: str, name: str, ws: str, go_root: bool) -> str:
    """The text of the shell's start file (lib/ws/shell/start.bash, its values quoted for bash)."""
    values = {'rcfile': rcfile, 'env_sh': f'{root}/env.sh', 'root': root, 'name': name, 'ws': ws,
              'env_sh_failed': f'ws activate: sourcing {root}/env.sh failed'}
    lines = {'wcd': wcd_function(), 'cd': f'cd {bash_quote(root)}\n' if go_root else ''}

    def value(match: re.Match) -> str:  # one pass: a value holding @name@ stays as it is
        return lines[match[1]] if match[1] else bash_quote(values[match[2]])
    text = (SHELL / 'start.bash').read_text(encoding='utf-8')
    return re.sub(r'^@(wcd|cd)@\n|@(rcfile|env_sh_failed|env_sh|root|name|ws)@', value, text, flags=re.MULTILINE)


# --- the command ----------------------------------------------------------------------------------------------------

def find(context: Context, name: str) -> Workspace | None:
    """The workspace of that name or at that path, else, for a path, the deepest one holding it."""
    workspaces = Workspaces(context)
    found = workspaces.find(name)
    if found is None and looks_like_path(name):
        found = workspaces.holding(name)
    return found


def main(context: Context, args: list[str]) -> int:
    env = command_environment(context)
    context = Context.from_environ(env, tool=context.tool)
    go_root = dry = False
    name = ''
    for arg in args:
        if arg in ('-h', '--help'):
            console.out(HELP)
            return 0
        if arg == '--root':
            go_root = True
        elif arg == '--dry-run':
            dry = True
        elif arg == '--print-wcd':
            sys.stdout.write(wcd_function())
            return 0
        elif arg.startswith('-'):
            log.error('unknown option %s', arg)
            return 2
        elif name:
            log.error('one workspace at a time')
            return 2
        else:
            name = arg
    if not name:
        print(USAGE, file=sys.stderr)
        return 2
    workspace = find(context, name)
    if workspace is None:
        held = ' holds that path' if looks_like_path(name) else ''
        log.error("no workspace '%s'%s (see: ws ls)", name, held)
        return 2
    root = str(workspace.root)
    shown_name = workspace.name or os.path.basename(root)
    if not os.path.isfile(f'{root}/env.sh') and workspace.kind == 'autoproj':
        log.error('%s/env.sh is missing (bootstrap the workspace first)', root)
        return 1
    if dry:
        console.out(f'ws activate: would open a shell in {shown_name} ({root})' + (', in its root' if go_root else ''))
        return 0

    try:
        rcfile = temporary_file(temporary_folder(env), 'ws-activate')
        # Removed by its own first line: bash reads it whole before running it.
        with open(rcfile, 'w', encoding='utf-8') as file:
            file.write(start_file(rcfile, root, shown_name, str(context.tool / 'bin' / 'ws'), go_root))
        for variable in CLEARED:
            env.pop(variable, None)
        save_base_environment(env)
    except OSError as error:
        log.error('%s', error)
        return 1
    sys.stdout.flush()
    sys.stderr.flush()
    signal.signal(signal.SIGPIPE, signal.SIG_DFL)  # Python ignores it, and the shell would inherit that
    try:
        os.execvpe('bash', ['bash', '--rcfile', rcfile, '-i'], env)
    except OSError as error:
        log.error('bash: %s', error.strerror)
        return 127
    return 127  # not reached
