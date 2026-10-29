"""ws workspace: make a workspace: ws workspace new <name> --kind <kind>.

Usage: ws workspace new <name> --kind autoproj|unreal-dev|packages|instance [--group <group>] [--path <dir>]
                        [--source <url> [--branch <b>] [--source-path <dir>]] [--url <repository url>]
                        [--no-plugins] [--dry-run]
Makes a workspace where none exists: copies the template (workspace/, or instance/ for --kind instance: the
instance's, else the built-in one ws bootstrap installs; WS_TEMPLATE names another) into ~/ws/<group>/<name>, or
~/ws/<name> without a group, or <dir>, filling its placeholders and never overwriting a file; makes it a git
repository (nothing committed), its .gitignore tracking what is workspace-only; lists it in the instance's .ws/config
([workspace "<name>"] path, and url with --url); installs the ws marketplace and its plugins at project scope and
adds the settings every workspace holds (the allow rules). --source names the upstream a workspace wraps (an
autoproj or unreal-dev buildconf), written to [source] for ws bootstrap to clone: into autoproj/ (autoproj), or the
folder named after the URL (unreal-dev); --branch defaults to main. A name is lowercase letters, digits and dashes, a
letter first, and must be new to the instance. --kind instance makes a new instance (default path: WS_HOME, when it
is not one yet). Then: ws -C <name> bootstrap.
"""
from __future__ import annotations

import logging
import os
import re
import subprocess
import sys
from pathlib import Path

from .. import console
from ..config import ConfigFile
from ..context import Context
from ..lib import collate
from ..roles import Roles, copied_lines, copy_template, valid_name
from ..workspace import Workspaces, is_workspace

HELP = __doc__.split('\n', 2)[2].rstrip('\n')
KINDS = ('autoproj', 'unreal-dev', 'packages', 'instance')
VALUED = ('--kind', '--group', '--path', '--source', '--branch', '--source-path', '--url')
GITHUB = (re.compile(r'https://github\.com/([^/]+/[^/]+)\.git'), re.compile(r'git@github\.com:([^/]+/[^/]+)\.git'))


class Refused(Exception):
    """A request `ws workspace new` turns down: the message follows `ws workspace new: `; exit 2."""


def basename(path: str, suffix: str = '') -> str:
    """basename(1): the last part of a path, a suffix taken off unless it is the whole of it."""
    base = path.rstrip('/').rsplit('/', 1)[-1] or ('/' if path.startswith('/') else '')
    return base[:-len(suffix)] if suffix and base.endswith(suffix) and base != suffix else base


def fill(values: list[tuple[str, str]], drop_group: bool):
    """The placeholders replaced in turn, line by line as the sed script did; without a group, the line
    `<tab>group = ...` goes."""
    def run(text: str) -> str:
        out = []
        for line in text.splitlines(keepends=True):
            for placeholder, value in values:
                line = line.replace(placeholder, value)
            if drop_group and line.startswith('\tgroup = '):
                continue
            out.append(line)
        return ''.join(out)
    return run


def quietly(call):
    """A search whose warnings (a workspace's config that does not parse) are not shown, as `2>/dev/null` hid
    them."""
    logger = logging.getLogger('ws.workspace')
    level = logger.level
    logger.setLevel(logging.CRITICAL)
    try:
        return call()
    finally:
        logger.setLevel(level)


def settings_lines(context: Context, root: Path) -> list[str]:
    """The settings every workspace holds (ws.claude.settings.workspace_settings), each line as printed here."""
    from ..claude.settings import workspace_settings
    return [' ' + line[2:] if line.startswith('  ') else line for line in workspace_settings(context, root)]


def allow_rules() -> tuple[str, ...]:
    from ..claude.settings import ALLOW_RULES
    return ALLOW_RULES


def new(context: Context, args: list[str]) -> int:
    options = {option: '' for option in VALUED}
    name = ''
    plugins, dry = True, False
    rest = list(args)
    while rest:
        arg = rest.pop(0)
        if arg in ('-h', '--help'):
            console.out(HELP)
            return 0
        if arg in VALUED:
            if not rest or not rest[0]:
                raise Refused(f'{arg} needs a value')
            options[arg] = rest.pop(0)
        elif arg == '--no-plugins':
            plugins = False
        elif arg == '--dry-run':
            dry = True
        elif arg.startswith('-'):
            raise Refused(f'unknown option {arg}')
        else:
            if name:
                raise Refused('one workspace at a time')
            name = arg
    kind, group, path_arg = options['--kind'], options['--group'], options['--path']
    source, branch, source_path, url = (options['--source'], options['--branch'], options['--source-path'],
                                        options['--url'])
    home = context.home

    if not name:
        print(HELP, file=sys.stderr)
        return 2
    if '/' in name:
        raise Refused(f'the group is a flag now: ws workspace new {name.rsplit("/", 1)[1]} '
                      f'--group {name.split("/", 1)[0]} ...')
    if not valid_name(name):
        raise Refused(f"'{name}': a name is lowercase letters, digits and dashes, starting with a letter")
    if group and not valid_name(group):
        raise Refused(f"'{group}': a group is lowercase letters, digits and dashes")
    if kind not in KINDS:
        raise Refused(f'--kind must be one of: {" ".join(KINDS)}')
    if source and kind not in ('autoproj', 'unreal-dev'):
        raise Refused('--source is for the kinds autoproj and unreal-dev')
    existing = quietly(lambda: Workspaces(context).find(name))
    if existing is not None and existing.name == name:
        raise Refused(f"a workspace '{name}' exists already, at {context.shown(existing.root)}")
    instance = ConfigFile(home / '.ws' / 'config') if is_workspace(home) else None
    if instance is not None and instance.get(f'workspace.{name}.path'):
        raise Refused(f"the instance lists a workspace '{name}' already")

    role = 'instance' if kind == 'instance' else 'workspace'
    chosen = context.environ.get('WS_TEMPLATE') or Roles(context).template(role)
    if not chosen:
        raise Refused(f'no template {role}/ in {home}/templates or {context.data}/templates (run: ws bootstrap)')
    template = Path(chosen)
    if not template.is_dir():
        raise Refused(f'no template at {chosen}')

    if not path_arg:
        if kind == 'instance':
            if is_workspace(home):
                raise Refused(f'{home} is an instance already: give the new one a --path')
            path_arg = str(home)
        else:
            path_arg = str(home / group / name) if group else str(home / name)
    path = Path(os.path.realpath(path_arg))
    if kind != 'instance' and is_workspace(path):
        raise Refused(f'{context.shown(path)} holds a workspace already')
    branch = branch or 'main'
    if source and not source_path:
        source_path = 'autoproj' if kind == 'autoproj' else basename(source, '.git')
    buildconf_dir = source_path or basename(source or 'buildconf', '.git')
    if kind == 'autoproj' and not source:
        buildconf_dir = 'autoproj'
    of_group = f' of the group `{group}`' if group else ''
    real_home = os.path.realpath(home)
    values = [('{{name}}', name), ('{{group}}', group or name), ('{{of_group}}', of_group), ('{{kind}}', kind),
              ('{{path}}', context.shown(path)), ('{{buildconf}}', source or '<buildconf url>'),
              ('{{branch}}', branch), ('{{buildconf_dir}}', buildconf_dir),
              ('{{home}}', os.path.relpath(real_home, path))]

    console.out(f'ws workspace new: {name} ({kind}) in {context.shown(path)}')
    copied = copy_template(template, path, kind, name, dry, fill(values, drop_group=not group),
                           order=collate.key(context.environ))
    console.out(*copied_lines(copied, dry))

    config = ConfigFile(path / '.ws' / 'config')
    if source:
        console.out(f'   [source] {source} ({branch}) into {source_path}/')
        if not dry:
            config.set('source.url', source)
            config.set('source.branch', branch)
            config.set('source.path', source_path)

    if (path / '.git').is_dir():
        console.out('   git    a repository already')
    else:
        console.out('   git    init (branch main, nothing committed)')
        if not dry:
            sys.stdout.flush()
            done = subprocess.run(['git', 'init', '-q', '-b', 'main', str(path)], env=context.environ)
            if done.returncode:
                return done.returncode

    # The instance lists its workspaces, by a path relative to it.
    listed = False
    if kind != 'instance' and is_workspace(home) and str(path).startswith(real_home + '/'):
        relative = str(path)[len(real_home) + 1:]
        console.out(f'   list   [workspace "{name}"] in {context.shown(home)}/.ws/config: path = {relative}'
                    + (f', url = {url}' if url else ''))
        if not dry:
            listing = ConfigFile(home / '.ws' / 'config')
            listing.set(f'workspace.{name}.path', relative)
            if url:
                listing.set(f'workspace.{name}.url', url)
        listed = True

    if plugins and kind != 'instance':
        commands = [f'claude plugin marketplace add {home}/.claude/plugins --scope project']
        commands += [f'claude plugin install {plugin}@ws --scope project' for plugin in ('ws', 'linter')]
        console.out(f'plugins (in {context.shown(path)}):')
        for command in commands:
            console.out(f'   {command}')
            if dry:
                continue
            sys.stdout.flush()
            try:
                done = subprocess.run(command.split(), cwd=path, stdout=subprocess.DEVNULL, env=context.environ)
                failed = done.returncode != 0
            except OSError as error:
                print(f'{command.split()[0]}: {error.strerror}', file=sys.stderr)
                failed = True
            if failed:
                raise Refused(f'failed: {command}')

    target = name if listed else context.shown(path)
    console.out(f'allow rules ({" ".join(allow_rules())}):')
    if dry:
        console.out(f'   {context.shown(path)}/.claude/settings.json')
    else:
        console.out(*settings_lines(context, path))

    console.out('', 'Then:', f'  ws -C {target} bootstrap   # its upstream, links and VS Code file, the build steps to run')
    repo = next((match.group(1) for match in (pattern.fullmatch(url) for pattern in GITHUB) if match), None)
    if repo:
        console.out(f'  gh repo create {repo} --private --source {context.shown(path)}')
    elif not url:
        console.out(f'  its remote, once it has one: git -C {context.shown(path)} remote add origin <url>')
        if listed:
            console.out(f'  and list it: git config -f {context.shown(home)}/.ws/config workspace.{name}.url <url>')
    return 0


def main(context: Context, args: list[str]) -> int:
    first = args[0] if args else ''
    if first in ('-h', '--help', ''):
        console.out(HELP)
        return 0
    if first != 'new':
        print(f"ws workspace: unknown command '{first}' (new)", file=sys.stderr)
        return 2
    try:
        return new(context, args[1:])
    except Refused as refused:
        print(f'ws workspace new: {refused}', file=sys.stderr)
        return 2
