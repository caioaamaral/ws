"""ws document: place a new document as its role says, or move one with every link to it rewritten

Usage: ws document write [-n] <role> <name> [--kind <kind>] [--package <p>] [--branch <b>] [--title "<t>"]
       ws document mv [-n] <old> <new>
       ws document roles [<role>]

write places a new document in the active workspace as its role says (the roles: `[role "<name>"]` in the instance's
and the workspace's .ws/config): at the role's path, <package>, <name>, <number> (the next free one, counting the
same folder under archived/) and <branch> filled in; one file, or a folder copied from the role's template. Each
file whose frontmatter names a kind is written by `mdquill write` (MDQUILL_VIA=ws document write), the role's own
kind replaced by --kind, which must extend it; the others are copied, {{name}} filled in. A trackable file
(<name>.trailer.md in the template, or a trackable file role) gets `mdtrack init`. Each file mdquill writes gets its
row in the workspace's table of documents (<workspace>/.ws/mdquill/documents.tsv). Every kind is checked before
anything is made. mdquill's guidelines for the kinds written are printed at the end. A kind no scope defines, or one
turned off (mdquill kinds <kind> off), is refused. A role whose documents a command makes (role.<role>.made-by,
such as `ws task new`) is refused too, and the command named.


mv moves a document (a file or a folder) and rewrites every link to it in the markdown of every workspace and of
the instance (WS_HOME), and the links of the moved files themselves. Paths are resolved to their real place first,
since ~/ws shows workspace documents through links. <new> ending in / (or an existing folder) puts <old> inside it.
A <new> named <name>.trailer.md for a plain .md also runs `mdtrack init`, which makes it trackable. A file git
tracks moves with `git mv`; a moved file its repository ignores where it lands (the instance's whiteboards) then
leaves the index (`git rm --cached`), its deletion staged. Links in a trackable file's trailer are left alone, and
a trackable file whose links changed needs a round (`mdtrack commit`), listed at the end. A moved document's row in
mdquill's table follows it in the table that holds it (`mdquill retrack`); when that table does not cover the new
place, the row moves to the new workspace's table, with a new id. mv exits 1 when a row could not follow; without
mdquill installed, the rows are left as they are. Not searched: the packages (<workspace>/src/), which never link
to workspace documents, and the scratchpads.

roles lists the roles of the active workspace, each with its kind and whether a document can be written from it:
on, off (the kind turned off in a scope), missing (no scope defines it) or made-by (a command makes its documents).
With <role>, it prints that role's fields (kind, path, shape, template, trackable, made by, the index its documents
are listed in) and exits 1, with the one line saying why, when no document can be written from it: a role's skill
runs it first and stops there.

-n, --dry-run: print what would change, change nothing.
"""
from __future__ import annotations

import argparse
import logging
import shutil

from .. import console
from ..context import Context
from ..documents import INSTALL, DocumentError, kinds, move, setup, write
from ..roles import Roles
from ..workspace import NoWorkspace, Workspaces

log = logging.getLogger('ws.commands.document')
HELP = __doc__.split('\n', 2)[2].strip()


def mv(context: Context, args: list[str]) -> int:
    dry = args[:1] in (['-n'], ['--dry-run'])
    args = args[1:] if dry else args
    if len(args) != 2:
        raise DocumentError('usage: ws document mv [-n] <old> <new>')
    planned = move.plan(context, *args)
    console.out(f'{"would move" if dry else "moved"} {context.shown(planned.old)} -> {context.shown(planned.new)}')
    console.out(*(f'  links: {context.shown(path)}' for path in planned.others))
    if dry:
        if planned.init:
            console.out(f'  then: mdtrack init {context.shown(planned.step)}')
        return 0
    problems = move.apply(context, planned)
    if planned.rounds:
        console.out('trackable files whose links changed, to record with mdtrack commit:',
                    *(f'  {context.shown(path)}' for path in planned.rounds))
    for problem in problems:
        log.warning('%s', problem)
    return 1 if problems else 0


def write_document(context: Context, args: list[str]) -> int:
    parser = argparse.ArgumentParser(prog='ws document write', add_help=True)
    parser.add_argument('role')
    parser.add_argument('name')
    parser.add_argument('--kind', help="a kind that extends the role's own")
    parser.add_argument('--package')
    parser.add_argument('--branch')
    parser.add_argument('--title')
    parser.add_argument('-n', '--dry-run', action='store_true')
    a = parser.parse_args(args)
    try:
        workspace = Workspaces(context).require('document')
    except NoWorkspace:
        raise DocumentError('no active workspace (ws activate <name>, or ws -C <name> document write ...)')
    planned = write.plan(context, workspace, a.role, a.name, kind=a.kind, package=a.package, branch=a.branch,
                         title=a.title)
    for item in planned.items:
        what = f'{item.kind}' + (', trackable' if item.trailer else '') if item.kind else 'from the template'
        console.out(f'{"would write" if a.dry_run else "write"} {context.shown(planned.final(item))} ({what})')
    if a.dry_run:
        return 0
    for voice in write.apply(planned, shown=context.shown):
        console.out('', voice)
    return 0


def roles(context: Context, args: list[str]) -> int:
    if len(args) > 1:
        raise DocumentError('usage: ws document roles [<role>]')
    try:
        workspace = Workspaces(context).require('document')
    except NoWorkspace:
        raise DocumentError('no active workspace (ws activate <name>, or ws -C <name> document roles ...)')
    if not shutil.which('mdquill', path=context.environ.get('PATH')):
        raise DocumentError(f'mdquill is not installed: {INSTALL.get("mdquill", "install mdquill")}')
    mdquill = write.Mdquill(context, workspace)
    if args:
        state = kinds.role_state(context, workspace, args[0], mdquill)
        rows = [('role', state.role), ('kind', f'{state.kind or "-"} ({state.state})'), ('path', state.path),
                ('shape', state.shape), ('trackable', 'yes' if state.track else 'no')]
        if state.made_by:
            rows.append(('made by', state.made_by))
        if state.template is not None:
            rows.append(('template', context.shown(state.template)))
        if state.index is not None:
            rows.append(('index', context.shown(state.index)))
        console.out(*(f'{key}: {value}' for key, value in rows))
        if not state.usable:
            log.error('%s', state.reason)
            return 1
        return 0
    names = Roles(context, workspace).names()
    states = [kinds.role_state(context, workspace, name, mdquill) for name in names]
    width = max([len(name) for name in names] + [4])
    kind_width = max([len(s.kind or '-') for s in states] + [4])
    console.out(f'{"role":<{width}}  {"kind":<{kind_width}}  {"state":<7}  path',
                *(f'{s.role:<{width}}  {s.kind or "-":<{kind_width}}  {s.state:<7}  {s.path}' for s in states))
    return 0


def session_hook(context: Context) -> int:
    """SessionStart (run by the plugin's hook, not a public command): warn when the role skills find no kinds."""
    from ..claude.hooks import on_documents
    said = on_documents(context)
    if said:
        console.out(said)
    return 0


def main(context: Context, argv: list[str]) -> int:
    if not argv or argv[0] in ('-h', '--help', 'help'):
        console.out(HELP)
        return 0 if argv else 2
    command, rest = argv[0], argv[1:]
    try:
        if command == 'mv':
            return mv(context, rest)
        if command == 'write':
            return write_document(context, rest)
        if command == 'roles':
            return roles(context, rest)
        if command == '--session-hook' and not rest:  # run by the plugin's SessionStart hook only
            return session_hook(context)
        if command == '--setup' and not rest:  # run by ws bootstrap only
            setup.git_setup(context, console.out)
            setup.mdquill_setup(context, console.out)
            return 0
        if command == '--lookup' and rest in ([], ['--check']):  # run by ws housekeeping only
            workspace = Workspaces(context).require('document')
            for tag, text in setup.lookup_lines(context, workspace, fix=not rest):
                console.out(f'{tag}\t{text}')
            return 0
        raise DocumentError(f'unknown command {command!r} (write, mv, roles)')
    except DocumentError as error:
        log.error('%s', error)
        return 1
