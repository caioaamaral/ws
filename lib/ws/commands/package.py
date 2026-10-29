"""ws package: make a package in the workspace's src/: ws package new <name> [--kind <kind>].

Usage: ws package new <name> [--kind <kind>] [--description <text>] [--dry-run]
Makes src/<name> in the target workspace (-C, the active one, or $CLAUDE_PROJECT_DIR) from a package template:
package/ without --kind, package-<kind>/ with it; the workspace's templates/, the instance's, then the built-in ones
ws bootstrap installs (WS_TEMPLATE names another). Fills {{name}}, {{description}} and {{date}}, makes it a git
repository (nothing committed), shows it in packages/ (ws manifest add) and adds it to the workspace's VS Code file.
Without --kind, only a workspace of kind packages has a package template: in autoproj and unreal-dev the buildconf
lists the packages. A name is lowercase letters, digits and dashes, a letter first.
"""
from __future__ import annotations

import datetime
import json
import subprocess
import sys
from pathlib import Path

from .. import console
from ..context import Context
from ..lib import collate
from ..roles import Roles, copied_lines, copy_template, valid_name
from ..workspace import Workspace, Workspaces
from . import manifest

HELP = __doc__.split('\n', 2)[2].rstrip('\n')
DEFAULT_DESCRIPTION = 'TODO: one-line description.'


class Refused(Exception):
    """A request `ws package new` turns down: the message follows `ws package new: `; exit 2."""


def fill(values: list[tuple[str, str]]):
    """The placeholders replaced in turn, as the sed script did."""
    def run(text: str) -> str:
        for placeholder, value in values:
            text = text.replace(placeholder, value)
        return text
    return run


def add_folder(code: Path, folder: str, name: str) -> str | None:
    """Add a folder to a VS Code workspace file: the line printed, None when it holds the folder already; ValueError
    when the file is not plain JSON."""
    try:
        data = json.loads(code.read_text())
        folders = data.get('folders', [])
        listed = folder in (entry.get('path') for entry in folders)
    except (OSError, ValueError, AttributeError, TypeError) as error:
        raise ValueError(str(error)) from error
    if listed:
        return None
    data.setdefault('folders', []).append({'name': name, 'path': folder})
    with open(code, 'w') as out:
        json.dump(data, out, indent=2, ensure_ascii=False)
        out.write('\n')
    return f'   vscode {folder} added to {code.name}'


def template_for(context: Context, workspace: Workspace, kind: str, name: str) -> tuple[str, Path]:
    """(role, template folder) of a new package; Refused when there is none."""
    ws_kind = workspace.kind
    if not kind:
        if ws_kind == 'packages':
            role = 'package'
        elif ws_kind == 'instance':
            raise Refused(f'the instance has no packages of its own: ws -C <workspace> package new {name}')
        else:
            raise Refused(f'a workspace of kind {ws_kind} has no package template: its buildconf lists the packages '
                          '(or give --kind)')
    else:
        if not valid_name(kind):
            raise Refused(f"'{kind}': not a kind")
        role = f'package-{kind}'
    chosen = context.environ.get('WS_TEMPLATE') or Roles(context, workspace).template(role)
    if not chosen or not Path(chosen).is_dir():
        raise Refused(f"no template {role}/ in the workspace's, the instance's or the built-in templates "
                      '(run: ws bootstrap)')
    return role, Path(chosen)


def new(context: Context, args: list[str]) -> int:
    name = kind = description = ''
    dry = False
    rest = list(args)
    while rest:
        arg = rest.pop(0)
        if arg in ('-h', '--help'):
            console.out(HELP)
            return 0
        if arg in ('--kind', '--description', '-d'):
            if not rest or not rest[0]:
                raise Refused(f'{"--kind" if arg == "--kind" else "--description"} needs a value')
            value = rest.pop(0)
            if arg == '--kind':
                kind = value
            else:
                description = value
        elif arg == '--dry-run':
            dry = True
        elif arg.startswith('-'):
            raise Refused(f'unknown option {arg}')
        else:
            if name:
                raise Refused('one package at a time')
            name = arg
    if not name:
        print(HELP, file=sys.stderr)
        return 2
    if not valid_name(name):
        raise Refused(f"'{name}': a name is lowercase letters, digits and dashes, starting with a letter")
    workspace = Workspaces(context).require('package')
    root = workspace.root
    _, template = template_for(context, workspace, kind, name)
    folder = root / 'src' / name
    if folder.exists():
        raise Refused(f'{context.shown(folder)} exists already')

    values = [('{{name}}', name), ('{{description}}', description or DEFAULT_DESCRIPTION),
              ('{{date}}', datetime.date.today().isoformat()), ('{{kind}}', kind or workspace.kind)]
    console.out(f'ws package new: {name} in {context.shown(folder)} (template {context.shown(template)})')
    copied = copy_template(template, folder, kind or workspace.kind, name, dry, fill(values),
                           order=collate.key(context.environ))
    console.out(*copied_lines(copied, dry))
    if dry:
        return 0

    sys.stdout.flush()
    done = subprocess.run(['git', 'init', '-q', '-b', 'main', str(folder)], env=context.environ)
    if done.returncode:
        return done.returncode
    console.out('   git    init (branch main, nothing committed)')
    try:
        lines = manifest.add(context, workspace, name)
    except manifest.NoPackage as error:
        print(f'ws manifest: {error}', file=sys.stderr)
        console.out(*(f'   {line}' for line in error.lines))
        return 1
    console.out(*(f'   {line}' for line in lines))

    # The workspace's VS Code file: one folder per package (left alone when it is not plain JSON).
    code = root / f'{workspace.name}.code-workspace'
    if code.is_file():
        try:
            line = add_folder(code, f'src/{name}', name)
        except ValueError:
            console.out(f'   note   add src/{name} to {code.name} by hand (not plain JSON)')
        else:
            if line:
                console.out(line)
    return 0


def main(context: Context, args: list[str]) -> int:
    first = args[0] if args else ''
    if first in ('-h', '--help', ''):
        console.out(HELP)
        return 0
    if first != 'new':
        print(f"ws package: unknown command '{first}' (new)", file=sys.stderr)
        return 2
    try:
        return new(context, args[1:])
    except Refused as refused:
        print(f'ws package new: {refused}', file=sys.stderr)
        return 2
