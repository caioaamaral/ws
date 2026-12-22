"""ws bootstrap: make this machine and a workspace ready: ws, its completion and templates, then the workspace (cloned first from a URL)

Usage: ws bootstrap [<url> [<path>]]
Always starts with the machine, quick and idempotent: the links ~/.local/bin/ws and lint-markdown, lint-mermaid,
render-mermaid, claude-metrics, the bash completion of ws and wcd, the built-in templates
(~/.local/share/ws/templates, where ws reads them), and the commands ws needs or uses (git, python3, claude, gh),
listed with how to install them.
Then the target workspace: cloned first from <url> into <path> (default: ~/ws/<group>/<name>, or ~/ws/<name>, read
from the clone's .ws/config; ~/ws itself for an instance), else -C, the active one or $CLAUDE_PROJECT_DIR; with
none, the machine only. For it: clones the upstream it wraps ([source] url, branch, path) when missing; runs ws
housekeeping (packages/, COLCON_IGNORE, isolated workspaces); prints the kind's build steps, to run by hand. On an
instance, also every workspace it lists ([workspace "<name>"] path, url): cloned when missing, then prepared the
same way, and the instance's links to their documents, reports and metrics made (ws.lib.links). Last, git's
drivers for trackable files in every repository that holds one (mdtrack, mdtrailer), .ws/mdquill in mdquill's
[lookup] dirs, and the settings every workspace holds (the allow rules). With a workspace, once per
machine (metrics.telemetry unset in the global config): claude-metrics' telemetry, the OpenTelemetry variables added
to Claude Code's user settings, said in yellow on stderr, and the receiver's systemd user service linked and
started; `ws config --global metrics.telemetry false` before turns it off. It also prints, and never takes, the
optional steps that start the sessions' inbox with no question (Claude Code's managed settings). ws bootstrap never
commits, never pushes, and installs nothing outside ~/.local but that user service.
"""
from __future__ import annotations

import logging
import os
import random
import re
import shutil
import string
import subprocess
import sys
from pathlib import Path

from .. import console
from ..config import ConfigFile
from ..context import Context
from ..workspace import Workspace, Workspaces, is_workspace

log = logging.getLogger('ws.commands.bootstrap')
HELP = __doc__.split('\n', 2)[2].rstrip('\n')
PROG = 'ws bootstrap'

# Installed once per machine; ws bootstrap only says it is missing (unreal-dev).
UNREAL = Path('/opt/UnrealEngine/current')
HOW = {
    'git': 'sudo apt install git',
    'python3': 'sudo apt install python3',
    'claude': 'curl -fsSL https://claude.ai/install.sh | bash',
    'gh': 'sudo apt install gh, then: gh auth login',
    'uv': 'curl -LsSf https://astral.sh/uv/install.sh | sh (without it, ws is a link to the checkout)',
    'ruby': 'sudo apt install ruby (autoproj)',
}
UNIT = 'claude-metrics-otel.service'


class Die(Exception):
    """The run stops: `ws bootstrap: <message>` on stderr, exit 2."""


def out(*lines: str) -> None:
    console.out(*lines)


def err(*lines: str) -> None:
    """Lines on stderr, after what stdout holds so far, so a merged stream keeps the order."""
    sys.stdout.flush()
    for line in lines:
        sys.stderr.write(line + '\n')
    sys.stderr.flush()


def which(context: Context, command: str) -> bool:
    """`command -v`: a name found on PATH, or a path to an executable."""
    return shutil.which(command, path=context.environ.get('PATH', os.defpath)) is not None


def run(context: Context, argv: list[str], **kwargs) -> subprocess.CompletedProcess:
    sys.stdout.flush()
    sys.stderr.flush()
    return subprocess.run(argv, env=kwargs.pop('env', context.environ), **kwargs)


# --- the machine ---------------------------------------------------------------------------------------------------

def link(context: Context, target: Path, path: Path) -> None:
    """Makes or fixes a symlink, saying what it did."""
    shown = context.shown
    if path.is_symlink() and os.readlink(path) == str(target):
        out(f'  ok      {shown(path)}')
    elif path.exists() and not path.is_symlink():
        err(f'  skip    {shown(path)} (a file, not a link: remove it to let ws bootstrap make the link)')
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.is_symlink():
            path.unlink()
        os.symlink(target, path)
        out(f'  link    {shown(path)} -> {shown(target)}')


def install_commands(context: Context, bin_dir: Path) -> None:
    """ws and claude-metrics, by uv when it is there (WS_UV: the checks' fake uv), else links to bin/."""
    uv = context.environ.get('WS_UV') or 'uv'
    commands = ('ws', 'claude-metrics')
    if not which(context, uv):
        for command in commands:
            link(context, context.tool / 'bin' / command, bin_dir / command)
        return
    for command in commands:  # the links an older ws bootstrap made would stop uv
        path = bin_dir / command
        if path.is_symlink() and os.path.realpath(path) == os.path.realpath(context.tool / 'bin' / command):
            path.unlink()
    bin_dir.mkdir(parents=True, exist_ok=True)
    env = {key: value for key, value in context.environ.items() if key != 'PYTHONPATH'}
    env['UV_TOOL_BIN_DIR'] = str(bin_dir)
    tool = context.shown(context.tool)
    try:
        done = run(context, [uv, 'tool', 'install', '--quiet', '--editable', str(context.tool)], env=env,
                   stderr=subprocess.PIPE, text=True)
        code, log_text = done.returncode, done.stderr
    except OSError as error:
        code, log_text = 126, str(error)
    if code == 0:
        out(f'  install ws, claude-metrics in {context.shown(bin_dir)} (uv tool install --editable {tool})')
        return
    lines = log_text.split('\n')
    if lines and lines[-1] == '':
        lines.pop()
    err(f'  fail    uv tool install --editable {tool}: {lines[-1] if lines else ""}')
    for command in commands:
        link(context, context.tool / 'bin' / command, bin_dir / command)


def install_links(context: Context) -> None:
    env = context.environ
    bin_dir = Path(env.get('XDG_BIN_HOME') or context.user_home / '.local' / 'bin')
    data_home = env.get('XDG_DATA_HOME') or str(context.user_home / '.local' / 'share')
    completions = Path(env.get('BASH_COMPLETION_USER_DIR') or f'{data_home}/bash-completion') / 'completions'
    out(f'{PROG}: links')
    install_commands(context, bin_dir)
    for command in ('ws', 'wcd'):
        link(context, context.tool / 'lib' / 'ws' / 'completion.bash', completions / command)
    link(context, context.tool / 'scripts' / 'linters' / 'markdown.py', bin_dir / 'lint-markdown')
    link(context, context.tool / 'scripts' / 'linters' / 'mermaid.sh', bin_dir / 'lint-mermaid')
    link(context, context.tool / 'scripts' / 'render' / 'mermaid.sh', bin_dir / 'render-mermaid')
    if str(bin_dir) not in env.get('PATH', '').split(':'):
        out(f"  note    {context.shown(bin_dir)} is not on PATH in this shell (Ubuntu's ~/.profile adds it at the "
            'next login)')


def same_tree(source: Path, dest: Path) -> bool:
    """What `diff -rq` finds equal: the same names, each a folder on both sides or a file with the same bytes."""
    try:
        names = sorted(os.listdir(source))
        if names != sorted(os.listdir(dest)):
            return False
        for name in names:
            left, right = source / name, dest / name
            if left.is_dir() != right.is_dir():
                return False
            if left.is_dir():
                if not same_tree(left, right):
                    return False
            elif left.read_bytes() != right.read_bytes():
                return False
    except OSError:
        return False
    return True


def temporary_folder(parent: Path, prefix: str) -> Path:
    """`mktemp -d <parent>/<prefix>XXXXXX`: a new folder, mode 700."""
    letters = string.ascii_letters + string.digits
    while True:
        path = parent / (prefix + ''.join(random.choice(letters) for _ in range(6)))
        try:
            path.mkdir(mode=0o700)
            return path
        except FileExistsError:
            continue


def remove(path: Path) -> None:
    """`rm -rf`."""
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.exists():
        shutil.rmtree(path)


def install_templates(context: Context) -> None:
    """Copies the package's templates/ to WS_DATA/templates, replacing what an older install put there."""
    source, dest = context.tool / 'templates', context.data / 'templates'
    out(f'{PROG}: built-in templates')
    if dest.is_dir() and not dest.is_symlink() and same_tree(source, dest):
        out(f'  ok      {context.shown(dest)}')
    else:
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = temporary_folder(dest.parent, dest.name + '.')
        shutil.copytree(source, tmp, symlinks=True, dirs_exist_ok=True)
        remove(dest)
        os.rename(tmp, dest)
        with os.scandir(dest) as entries:  # in the order the file system gives, as find lists them
            folders = [entry.name for entry in entries if entry.is_dir(follow_symlinks=False)]
        out(f'  install {context.shown(dest)} ({" ".join(folders)})')
    linked = context.home / 'templates'
    if linked.is_symlink() and os.path.realpath(linked) == os.path.realpath(source):
        out(f"  note    {context.shown(context.home)}/templates links into the package: remove the link, the "
            "instance's own templates go in a real folder there")


def requirements(context: Context, kinds: list[str]) -> None:
    """The commands missing, with how to install them."""
    needed = ['git', 'python3', 'claude', 'gh', 'uv'] + (['ruby'] if 'autoproj' in kinds else [])
    missing = []
    for command in needed:
        found = which(context, context.environ.get('WS_UV') or 'uv') if command == 'uv' else which(context, command)
        if not found:
            missing.append(command)
    if 'unreal-dev' in kinds and not UNREAL.is_dir():
        missing.append('unreal')
    if not missing:
        return
    out(f'{PROG}: not installed (install them, then run ws bootstrap again)')
    for command in missing:
        if command == 'unreal':
            out(f'  missing {UNREAL}: the engine, installed once per machine (unreal-dev)')
        else:
            out(f'  missing {command}: {HOW[command]}')


def telemetry(context: Context) -> None:
    """claude-metrics' telemetry, set up once per machine: the variables in the user's Claude Code settings and the
    receiver's user service; metrics.telemetry in the global config says it was done (true) or refused (false). It is
    off when that key is false or the user's Claude Code settings turn telemetry off; then nothing is set up, and what
    an earlier setup left (the variables, the running service) `ws config --global metrics.telemetry false` takes
    away."""
    from ..claude import settings
    out('', f"{PROG}: claude-metrics' telemetry (metrics.telemetry in {context.shown(context.global_config)})")
    state = ConfigFile(context.global_config, strict=False).get('metrics.telemetry') or ''
    if state.lower() in ('false', 'no', 'off', '0'):  # read as git reads a boolean: any of its false words is off
        state = 'false'
    off = ''
    if state == 'false':
        off = 'metrics.telemetry is false'
    elif settings.claude_turns_off(context):
        off = f'CLAUDE_CODE_ENABLE_TELEMETRY is off in {context.shown(settings.user_settings(context))}'

    def running() -> bool:
        return settings.systemctl_found(context) and settings.systemctl(context, 'is-active', '--quiet', UNIT)

    if off:
        out(f'  ok      off ({off})')
        if running():
            out('  note    the receiver still runs: ws config --global metrics.telemetry false stops it')
        return
    if state:
        if running():
            out('  ok      on, the receiver running')
        else:
            out(f'  note    on, but the receiver is not running: systemctl --user enable --now {UNIT}')
        return
    # set up by the key's apply step (ws.apply), the one ws config runs: it writes the key only once it could
    set_key(context, 'metrics.telemetry', 'true')


def set_key(context: Context, name: str, value: str) -> int:
    """`ws config --global <name> <value>` in this process, its messages said as `ws config: ...`."""
    from . import config
    logger = logging.getLogger('ws')
    handlers, level = list(logger.handlers), logger.level
    console.setup('config', 0, environ=context.environ)
    try:
        sys.stdout.flush()
        return config.main(context, ['--global', name, value])
    except Exception as error:  # noqa: BLE001 (ws config failing never ends ws bootstrap: `|| true`)
        logging.getLogger('ws.commands.config').error('%s', error)
        return 1
    finally:
        sys.stdout.flush()
        for handler in list(logger.handlers):
            logger.removeHandler(handler)
        for handler in handlers:
            logger.addHandler(handler)
        logger.setLevel(level)


# --- a workspace ---------------------------------------------------------------------------------------------------

def clone(context: Context, url: str, path: Path, branch: str = '') -> None:
    out(f'  clone   {url}{f" ({branch})" if branch else ""} -> {context.shown(path)}')
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        failed = run(context, ['git', 'clone', '-q', *(['-b', branch] if branch else []), url, str(path)]).returncode
    except OSError as error:  # no git: bash said so, then that the clone failed
        err(f'{PROG}: git: {error.strerror}')
        failed = 127
    if failed:
        raise Die(f'git clone {url} failed')


def url_basename(url: str) -> str:
    """`basename <url> .git`."""
    name = url.rstrip('/').rsplit('/', 1)[-1] or ('/' if url.startswith('/') else '')
    return name[:-4] if name.endswith('.git') and name != '.git' else name


def housekeeping(context: Context, root: Path, name: str) -> None:
    done = run(context, [str(context.tool / 'bin' / 'ws'), '-C', str(root), 'housekeeping', '--no-gh'],
               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
    if done.returncode == 0:
        out('  ok      ws housekeeping')
        return
    out(f'  note    ws housekeeping reports what is left (ws -C {name} housekeeping):')
    text = done.stdout.decode(errors='replace').rstrip('\n')
    lines = [line for line in text.split('\n') if line and not re.match(r' +ok: ', line)]
    out(*(re.sub(r'^ *', ' ' * 12, line, count=1) for line in lines[:20]))


def prepare(context: Context, root: Path) -> None:
    """A workspace's upstream, its housekeeping, its build steps."""
    workspace = Workspace(root)
    name, kind = workspace.name, workspace.kind
    out('', f'{PROG}: {name} ({kind}) at {context.shown(root)}')
    url = workspace.get('source.url') or ''
    folder = ''
    if url:
        branch = workspace.get('source.branch') or ''
        folder = workspace.get('source.path') or url_basename(url)
        if os.path.exists(f'{root}/{folder}'):
            out(f'  ok      {folder}/ (its upstream, {url})')
        else:
            clone(context, url, Path(f'{root}/{folder}'), branch)
    if kind != 'instance':
        housekeeping(context, root, name)
    shown = context.shown(root)
    if kind == 'autoproj':
        if (root / 'env.sh').is_file():
            return
        out('  then, by hand:', f'            cd {shown}',
            '            wget https://raw.githubusercontent.com/rock-core/autoproj/master/bin/autoproj_install',
            '            ruby autoproj_install && . env.sh && aup && amake')
    elif kind == 'unreal-dev':
        try:
            if os.listdir(root / 'src'):
                return
        except OSError:
            pass
        out('  then, by hand:', f'            cd {shown}',
            f'            UNREAL_ENGINE_DIR={UNREAL} ./{folder or "<buildconf>"}/bootstrap.sh --skip-deps '
            f'--workspace-dir {shown}',
            '            unreal-dev vcs import && unreal-dev build')
    elif kind == 'packages':
        manifest = ConfigFile(root / '.ws' / 'manifest', strict=False)
        missing = []
        for package, _ in manifest.get_regexp(r'^package\..*\.path$'):
            package = package[len('package.'):-len('.path')]
            if package and not os.path.exists(f'{root}/{manifest.get(f"package.{package}.path") or ""}'):
                missing.append(package)
        if missing:
            out(f'  then, by hand: clone the packages into src/ ({" ".join(missing)}), each its own repository')


def instance_workspaces(context: Context, root: Path) -> None:
    """The workspaces the instance lists: cloned when missing, then each prepared."""
    for name, rel, url in Workspace(root).listed():
        path = Path(f'{root}/{rel}')
        if not is_workspace(path):
            if os.path.exists(path):
                out(f'  skip    {rel}: exists, holds no workspace')
                continue
            if not url:
                out(f'  skip    {name}: listed with no url')
                continue
            clone(context, url, path)
        prepare(context, Path(os.path.realpath(path)))


def instance_links(context: Context, root: Path) -> None:
    from ..lib import links
    out('', f"{PROG}: the instance's links")
    labels = {'made': 'link   ', 'ok': 'ok     ', 'problem': 'note   ', 'note': 'note   '}
    for tag, text in links.findings(root, root):
        if tag in labels:
            out(f'  {labels[tag]} {text}')


def empty(path: Path) -> bool:
    """Whether `ls -A <path>` prints nothing: a folder with no entry (or one it cannot read); never a file."""
    if not path.is_dir():
        return not os.path.lexists(path)
    try:
        return not os.listdir(path)
    except OSError:
        return True


def place(context: Context, url: str, cloned: Path, home: Path) -> Path:
    """Clones url into cloned (a staging folder's), then moves it where its .ws/config says: ~/ws/<group>/<name>, or
    beside what ~/ws holds for an instance. Returns where it went."""
    clone(context, url, cloned)
    if not is_workspace(cloned):
        raise Die(f'{url} holds no workspace (no .ws/config)')
    found = Workspace(cloned)
    name, group = found.name, found.group
    if found.kind != 'instance' and not name:
        raise Die(f'{url} names no workspace (no workspace.name in its .ws/config): give a <path>')
    if found.kind != 'instance' and ('/' in name or {'', '.', '..'} & {name, *(group.split('/') if group else ())}):
        raise Die(f'{url} names its workspace {f"{group}/" if group else ""}{name}, which is no folder below '
                  f'{context.shown(home)}: give a <path>')
    placed = str(home) if found.kind == 'instance' else f'{home}/{f"{group}/" if group else ""}{name}'
    target = Path(placed)
    there = Die(f'{context.shown(placed)} exists already (give a <path>)')
    if (os.path.lexists(target) and (target.is_symlink() or not empty(target)) and placed != str(home)) or \
            is_workspace(target):
        raise there
    if placed == str(home):  # an instance into an existing ~/ws: its files beside what is there, none replaced
        clashes = [entry for entry in sorted(os.listdir(cloned)) if os.path.lexists(home / entry)]
        if clashes:
            raise Die(f'{context.shown(home)} holds {", ".join(clashes)} already, as the instance does: move '
                      f'{"them" if len(clashes) > 1 else "it"} away, then run it again')
        for entry in os.listdir(cloned):
            os.rename(cloned / entry, home / entry)
    else:
        if target.is_dir():  # an empty folder: the clone takes its place, not a place inside it
            try:
                target.rmdir()
            except OSError:  # one it cannot read, which empty() took for empty
                raise there from None
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(cloned), placed)
    out(f'  place   {context.shown(placed)}')
    return target


def from_url(context: Context, url: str, path: str) -> Path:
    """Clones the workspace at url into path, or where its .ws/config says; returns its real root."""
    if path:
        target = Path(os.path.realpath(os.path.abspath(path)))
        if target.exists() and not empty(target):
            raise Die(f'{context.shown(target)} exists and is not empty')
        clone(context, url, target)
    else:
        home = context.home
        home.mkdir(parents=True, exist_ok=True)
        staging = temporary_folder(home, '.bootstrap.')
        try:
            target = place(context, url, staging / 'clone', home)
        finally:  # whatever happened to the clone, the staging folder goes
            remove(staging)
    if not is_workspace(target):
        raise Die(f'{url} holds no workspace (no .ws/config)')
    return Path(os.path.realpath(target))


def documents(context: Context) -> None:
    """`ws document --setup`: git's drivers for trackable files and mdquill's lookup dirs."""
    from ..documents import setup
    out('', f'{PROG}: trackable files and mdquill')
    said: list[str] = []
    try:
        setup.git_setup(context, said.append)
        setup.mdquill_setup(context, said.append)
    except Exception as error:  # noqa: BLE001 (ws document --setup failing never ended ws bootstrap)
        message = f'ws document: {error}'
        if console.colored(sys.stderr, context.environ):
            message = f'\033[31m{message}\033[0m'
        err(message)
        out(*(f'  {line}' for line in said or ['']))
        return
    if said:
        out(*(f'  {line}' for line in said))
    else:
        out("  ok      every repository holding *.trailer.md, and mdquill's [lookup] dirs")


def workspace_settings(context: Context) -> None:
    from ..claude import settings
    out('', f'{PROG}: workspace settings ({" ".join(settings.ALLOW_RULES)})')
    for workspace in Workspaces(context).all():
        out(*settings.workspace_settings(context, workspace.root))


def inbox_channel(context: Context) -> None:
    """How the sessions' inbox starts: with no question, or the steps the user may take for that."""
    from ..claude import channel
    out('', f"{PROG}: the ws inbox's channel")
    out(*channel.steps(context))


# --- run -----------------------------------------------------------------------------------------------------------

def parse(args: list[str]) -> tuple[str, str] | None:
    url = path = ''
    for arg in args:
        if arg in ('-h', '--help'):
            return None
        if arg.startswith('-'):
            raise Die(f'unknown option {arg}')
        if not url:
            url = arg
        elif not path:
            path = arg
        else:
            raise Die('too many arguments')
    return url, path


def bootstrap(context: Context, url: str, path: str) -> None:
    install_links(context)
    install_templates(context)
    target: Path | None = None
    if url:
        target = from_url(context, url, path)
    else:
        resolved = Workspaces(context).resolve()
        target = resolved.workspace.root if resolved else None
    kinds: list[str] = []
    if target is not None:
        prepare(context, target)
        kinds.append(Workspace(target).kind)
        if kinds[0] == 'instance':
            instance_workspaces(context, target)
            instance_links(context, target)
            kinds += [Workspace(Path(f'{target}/{rel}')).kind for _, rel, _ in Workspace(target).listed()]
    documents(context)
    workspace_settings(context)
    if target is not None:
        telemetry(context)
        inbox_channel(context)
    out('')
    requirements(context, kinds)
    if target is None:
        out(f'{PROG}: the machine only (no workspace: give a URL, -C <workspace>, or run it in an activated shell)')


def main(context: Context, args: list[str]) -> int:
    try:
        parsed = parse(args)
        if parsed is None:
            out(HELP)
            return 0
        bootstrap(context, *parsed)
        return 0
    except Die as error:
        sys.stdout.flush()
        log.error('%s', error)
        return 2
    finally:
        sys.stdout.flush()
