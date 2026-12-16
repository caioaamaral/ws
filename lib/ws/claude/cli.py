"""`ws claude`: the command line of ws.claude, its help as the script before the port had it, and the dispatch.

Only this module prints the commands' output and reads the terminal: each command's module returns what to print, or
an Exec (fork, resume) that replaces ws with Claude Code, logs its warnings, and raises ClaudeError to refuse. The
inbox server (`ws claude inbox`) is the exception: it talks JSON-RPC on stdin and stdout itself.
"""
from __future__ import annotations

import argparse
import os
import sys

from . import events, text
from .place import ClaudeError, Place

DESCRIPTION = """Manage a workspace's Claude Code sessions.

Every session is started from the workspace root, so all of them share one memory folder. An
entrypoint is a session that is never worked in: it is only forked. Names follow Docker's,
<workspace>[/<package>][:<topic>], with <workspace> the workspace.name of the workspace's .ws/config: the
workspace entrypoint is <workspace>, a package's is <workspace>/<package>, and their forks are
<entrypoint>:<topic>.
"""


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(prog='ws claude', description=DESCRIPTION,
                                  formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = top.add_subparsers(dest='command', metavar='<command>')

    sub = commands.add_parser('list', aliases=['ls'], help='list sessions: entrypoints, forks, state')
    sub.add_argument('--stale', action='store_true', help='only stale and legacy sessions')
    sub.add_argument('--json', action='store_true',
                     help='one JSON object for tools (the contract is in doc/claude-code.md); --stale is ignored')
    sub.add_argument('--all', action='store_true', help='every workspace ws ls finds, not only this one; '
                     'needs no active workspace')
    sub.set_defaults(func=cmd_list)

    entry = commands.add_parser('entrypoint', aliases=['ep'], help='add, tag or remove entrypoints')
    entry_commands = entry.add_subparsers(dest='entry_command', metavar='<action>', required=True)
    sub = entry_commands.add_parser('add', help='create the entrypoint of a package ("workspace" for the workspace)')
    sub.add_argument('package', help='package folder under src/, or "workspace"')
    sub.add_argument('--name', help='entrypoint name (default: <workspace> or <workspace>/<package-with-dashes>, '
                     '<workspace> being workspace.name of .ws/config)')
    sub.add_argument('--session', help='register an existing session instead of creating one')
    sub.set_defaults(func=cmd_entrypoint_add)
    sub = entry_commands.add_parser('tag', help='set a tag that prefixes the names of its forks instead of its name')
    sub.add_argument('name')
    sub.add_argument('tag', help='e.g. tvw for threed_viewer_widget')
    sub.set_defaults(func=cmd_entrypoint_tag)
    sub = entry_commands.add_parser('remove', help='stop treating a session as an entrypoint')
    sub.add_argument('name')
    sub.set_defaults(func=cmd_entrypoint_remove)

    sub = commands.add_parser('refresh', help='recreate entrypoints from the current files; record or list requests',
                              description='Without arguments, lists the pending refresh requests.')
    sub.add_argument('names', nargs='*', metavar='entrypoint', help='entrypoints to recreate, in parallel')
    sub.add_argument('--request', metavar='REASON',
                     help="record that an entrypoint (default: this session's) needs a refresh, and why")
    sub.add_argument('--hook', action='store_true', help='SessionStart hook: tell a fork its entrypoint is stale')
    sub.set_defaults(func=cmd_refresh)

    sub = commands.add_parser('fork', help='start a session from an entrypoint, named <entrypoint>:<topic>',
                              epilog='Arguments ws does not know are passed to claude (e.g. --model opus). Run from '
                              'inside a Claude Code session ($CLAUDE_CODE_SESSION_ID set), it writes a handoff for '
                              'the fork and prints the start command instead of starting Claude (ws claude handoff '
                              '--list).')
    sub.add_argument('entrypoint', help='e.g. robots-sim or robots-sim/renderer')
    sub.add_argument('topic', nargs='?', help='short topic; the session is named <entrypoint>:<topic>, e.g. '
                     'robots-sim/renderer:shadows (a topic that already has a colon is used as the '
                     'whole name; an entrypoint with a tag names its forks <tag>:<topic>). With --task it may be '
                     'left out: <task-name>-<id>-<title> for a subtask, <task-name>-lead for the lead')
    sub.add_argument('--name', help='name the session (and its terminal) exactly this instead of <entrypoint>:<topic>')
    sub.add_argument('--goal', help='one line: what the session is for (shown to the sessions running alongside)')
    sub.add_argument('--paths', nargs='+', metavar='GLOB',
                     help="the session's bounds, globs relative to the workspace root (default: the entrypoint's)")
    sub.add_argument('--handoff', metavar='FILE',
                     help='start from a handoff: the goal and paths of its frontmatter (else its title as the goal) '
                     'are the defaults of --goal and --paths, and the first message tells it to follow it')
    sub.add_argument('--prompt', metavar='TEXT',
                     help='the first message ("-" reads it from stdin); its first line is the goal unless --goal or '
                     '--handoff gives one; with --handoff it follows the handoff line')
    sub.add_argument('--task', metavar='TASK', help='work on a task (ws task): <package>/<name>, or <name>; the fork '
                     'gets WS_TASK and WS_SUBTASK, and its peers within the task first')
    sub.add_argument('--subtask', metavar='s<N>', help="with --task: the active subtask it works on; the subtask's "
                     'paths become its bounds, and the subtask names it in `fork`')
    sub.add_argument('--lead', action='store_true', help="with --task: make it the task's lead (task.md's `lead`), "
                     'which gets the answers to the inbox as requests')
    sub.add_argument('--start', action='store_true',
                     help='start Claude even from inside a Claude Code session (there, fork writes a handoff instead)')
    sub.add_argument('--print', action='store_true', help='print the command that starts this fork; record nothing')
    sub.set_defaults(func=cmd_fork)

    sub = commands.add_parser(
        'request', help='ask a session that is not running for work, waiting until it is resumed; list, close',
        description='Writes <workspace>/.ws/agents/requests/<session>/<id>.md. The session takes it at its next start '
        '(the SessionStart hook `request --hook`) and runs `ws claude request --done <id>` when the work is done. Not '
        "the entrypoints' refresh requests (ws claude refresh --request).")
    sub.add_argument('session', nargs='?', help='name, id or id prefix of the session the request is for')
    sub.add_argument('text', nargs='?', help='what to do ("-" reads it from stdin)')
    sub.add_argument('--now', action='store_true', help='ask for the session to be resumed at once (a ws window does '
                     'it; without one the request waits like any other)')
    sub.add_argument('--queue', action='store_true', help='leave the request even when the session runs without the '
                     'ws inbox: it takes it at its next start')
    sub.add_argument('--done', metavar='ID', help='mark a request done')
    sub.add_argument('--decline', metavar='ID', help='mark a request declined (with --reason)')
    sub.add_argument('--take', metavar='ID', help='mark a pending request taken; fails when it is not pending')
    sub.add_argument('--back', metavar='ID', help='put a taken request back to pending (with --reason)')
    sub.add_argument('--reason', metavar='TEXT', help='with --decline or --back: one line, why')
    sub.add_argument('--by', metavar='WHO', help='with --take: who takes it (default: this session, or pid <n>)')
    sub.add_argument('--list', action='store_true', help='the open requests (pending and taken) of the workspace')
    sub.add_argument('--json', action='store_true', help='with --list: a JSON array')
    sub.add_argument('--hook', action='store_true', help="SessionStart hook: hand a session its requests")
    sub.add_argument('--prune', action='store_true', help='delete the closed requests past the kept days (claude.'
                     'requests-kept-days, cleanupPeriodDays), as writing a request does; for ws housekeeping')
    sub.add_argument('--check', action='store_true', help='with --prune: count them, delete nothing')
    sub.set_defaults(func=cmd_request)

    sub = commands.add_parser('handoff', help='the handoffs asked for new sessions: list, take, put back, decline',
                              description='A handoff written by `ws claude fork` inside a session names its fork in '
                              'its frontmatter (`for`); a ws window takes it, starts it (`fork --handoff`, which marks '
                              'it started) or declines it.')
    sub.add_argument('--list', action='store_true', help='the open handoffs (pending, taken) whose fork has not started')
    sub.add_argument('--json', action='store_true', help='with --list: a JSON array')
    sub.add_argument('--take', metavar='HANDOFF', help='mark a pending handoff taken (name or path)')
    sub.add_argument('--back', metavar='HANDOFF', help='put a taken handoff back to pending (with --reason)')
    sub.add_argument('--decline', metavar='HANDOFF', help='mark a handoff declined (with --reason)')
    sub.add_argument('--reason', metavar='TEXT', help='with --decline or --back: one line, why')
    sub.add_argument('--by', metavar='WHO', help='with --take: who takes it (default: this session, or pid <n>)')
    sub.set_defaults(func=cmd_handoff)

    sub = commands.add_parser('scope', help="show or set a session's goal and bounds (default: this session)")
    sub.add_argument('session', nargs='?', help='name, id or id prefix (default: $CLAUDE_CODE_SESSION_ID)')
    sub.add_argument('--goal', help='one line: what the session is for')
    paths = sub.add_mutually_exclusive_group()
    paths.add_argument('--set-paths', nargs='+', metavar='GLOB',
                       help='replace the bounds with these globs (relative to the workspace root)')
    paths.add_argument('--reset-paths', action='store_true', help="go back to the entrypoint's bounds")
    sub.add_argument('--paths', nargs='+', metavar='GLOB',
                     help='add these globs (relative to the workspace root) to the bounds')
    sub.add_argument('--drop-paths', nargs='+', metavar='GLOB', help='remove these globs from the bounds')
    sub.add_argument('--done', action='store_true',
                     help='the goal is reached: mark the session done and archive the handoff it started from '
                     '(a new --goal clears it)')
    sub.set_defaults(func=cmd_scope)

    sub = commands.add_parser('brief', help="keep this session's brief, read by the VS Code window")
    actions = sub.add_subparsers(dest='action', required=True, metavar='ACTION')
    act = actions.add_parser('set', help="where the goal stands: what is done, what is next")
    act.add_argument('--done', help='one to three lines: what is done toward the goal')
    act.add_argument('--next', help='one line: what comes next, and what waits for the user')
    act = actions.add_parser('ask', help='add a question for the user; prints its id')
    act.add_argument('text')
    act.add_argument('--option', action='append', metavar='LABEL[=DETAIL]', help='a choice (repeat for each)')
    act.add_argument('--recommend', metavar='LABEL', help='the label of the choice recommended')
    act.add_argument('--link', metavar='PATH[:LINE]', help='what to read before answering, relative to the workspace')
    act.add_argument('--side', action='store_true', help='a question off the goal')
    act = actions.add_parser('drop', help='remove questions that no longer apply')
    act.add_argument('ids', nargs='+', metavar='ID')
    act = actions.add_parser('show', help='the brief as it stands')
    act.add_argument('--json', action='store_true')
    act = actions.add_parser('read', help='for the window: check brief files and print them as JSON')
    act.add_argument('files', nargs='+', metavar='FILE')
    act = actions.add_parser('answer', help='for the window: record the answers given as JSON')
    act.add_argument('--answers', required=True, metavar='JSON',
                     help='{"<id>": {"text": "<question as shown>", "answer": "<text>"}}')
    act = actions.add_parser('delivered', help='for the window: the answers of these questions reached the session')
    act.add_argument('ids', nargs='+', metavar='ID')
    act = actions.add_parser('seen', help='for the window: the user read a brief that asks nothing')
    for act in actions.choices.values():
        if act.prog.split()[-1] not in ('read',):
            act.add_argument('--session', help='name, id or id prefix (default: $CLAUDE_CODE_SESSION_ID)')
    sub.set_defaults(func=cmd_brief)

    sub = commands.add_parser('peers', help='running sessions whose bounds overlap a session (default: this one)')
    sub.add_argument('session', nargs='?', help='name, id or id prefix (default: $CLAUDE_CODE_SESSION_ID)')
    sub.add_argument('--hook', action='store_true', help='read a SessionStart/UserPromptSubmit hook event on stdin')
    sub.set_defaults(func=cmd_peers)

    sub = commands.add_parser('inbox', help='for Claude Code: the MCP server that pushes requests into a running '
                              'session (fork and resume start it)')
    sub.add_argument('session_id')
    sub.set_defaults(func=cmd_inbox)

    sub = commands.add_parser('resume', help='resume a session by name, id or id prefix')
    sub.add_argument('session')
    sub.set_defaults(func=cmd_resume)

    sub = commands.add_parser('context', help="show a session's instructions, memory and files, with sources")
    sub.add_argument('session', help='name, id or id prefix')
    sub.add_argument('--all', action='store_true', help='list every file, not only the top 15')
    sub.set_defaults(func=cmd_context)

    sub = commands.add_parser('rm', help='delete a session')
    sub.add_argument('session')
    sub.add_argument('-y', '--yes', action='store_true')
    sub.set_defaults(func=cmd_remove)

    sub = commands.add_parser('rename', help='rename an entrypoint or a fork (registry and transcript)')
    sub.add_argument('old', help='name, id or id prefix')
    sub.add_argument('new')
    sub.set_defaults(func=cmd_rename)

    sub = commands.add_parser(
        'relocate', help="follow a moved workspace folder: Claude's project folder, transcripts, registry",
        description='Run after moving a workspace folder, with none of its sessions running. Renames the Claude Code '
        "project folder of the old root to the new root's (merging when it exists), rewrites the cwd of every "
        "transcript record, and the absolute paths of the moved workspace's sessions.json (bounds, handoff).")
    sub.add_argument('old_root', help='where the workspace was')
    sub.add_argument('new_root', help='where it is now')
    sub.add_argument('--dry-run', action='store_true', help='print what would change; change nothing')
    sub.add_argument('--rename-sessions', action='store_true',
                     help='also rename the sessions to <name>[/<package>][:<topic>], workspace.name from the new .ws/config')
    sub.set_defaults(func=cmd_relocate)

    sub = commands.add_parser('prune', help='delete stale forks and legacy sessions, or the done forks')
    sub.add_argument('--days', type=int, default=14, help='stale after this many days (default 14)')
    sub.add_argument('--done', action='store_true',
                     help='delete instead the forks marked done (scope --done) that are no longer running')
    sub.add_argument('-y', '--yes', action='store_true')
    sub.set_defaults(func=cmd_prune)
    return top


# ----- the terminal ---------------------------------------------------------------------------------------------------

def say(*lines: str) -> None:
    for line in lines:
        print(line)


def say_now(*lines: str) -> None:
    """A progress line, shown at once: a setup takes minutes."""
    for line in lines:
        print(line, flush=True)


def confirm(question: str) -> bool:
    if not sys.stdin.isatty():
        return False
    return input(f'{question} [y/N] ').strip().lower() in ('y', 'yes')


def stdin_text() -> str:
    return sys.stdin.read()


def run_exec(place: Place, started) -> int:
    """Replaces ws with Claude Code; returns only in a spec, where os.execvpe is replaced."""
    say(*started.said)
    os.chdir(started.cwd)
    sys.stdout.flush()
    os.execvpe(started.argv[0], started.argv, place.child_environ(**started.environ))
    return 0


# ----- the commands ---------------------------------------------------------------------------------------------------

def cmd_list(place: Place, args) -> int:
    from . import listing
    if args.json:
        say(listing.as_json(place, args.all))
    elif args.all:
        for lines in listing.tables(place, args.stale):
            say(*lines)
    else:
        say(*listing.table(place, args.stale))
    return 0


def cmd_entrypoint_add(place: Place, args) -> int:
    from . import entrypoints
    say(entrypoints.add(place, args.package, args.name, args.session, say_now))
    return 0


def cmd_entrypoint_tag(place: Place, args) -> int:
    from . import entrypoints
    say(entrypoints.tag(place, args.name, args.tag))
    return 0


def cmd_entrypoint_remove(place: Place, args) -> int:
    from . import entrypoints
    say(entrypoints.remove(place, args.name))
    return 0


def cmd_refresh(place: Place, args) -> int:
    from . import entrypoints, hooks
    if args.request:
        say(entrypoints.request_refresh(place, args.names, args.request))
    elif args.hook:
        said = hooks.on_refresh(place, stdin_text())
        if said:
            say(said)
    elif args.names:
        return 0 if entrypoints.refresh(place, list(dict.fromkeys(args.names)), say_now) else 1
    else:
        say(entrypoints.pending_requests(place))
    return 0


def cmd_fork(place: Place, args) -> int:
    from . import fork
    if args.prompt == '-':
        fork.check_claude_args(args.claude_args)  # refuses before waiting on stdin
        args.prompt = stdin_text().strip()
    result = fork.fork(place, args, confirm, say_now)
    if isinstance(result, list):
        say(*result)
        return 0
    return run_exec(place, result)


def cmd_request(place: Place, args) -> int:
    from . import requests
    actions = [a for a in ('done', 'decline', 'take', 'back', 'list', 'hook') if getattr(args, a)]
    if len(actions) > 1:
        raise ClaudeError('ws claude: give one of --done, --decline, --take, --back, --list, --hook')
    if actions and (args.session or args.now or args.queue):
        raise ClaudeError(f'ws claude: --{actions[0]} takes no session, text, --now or --queue')
    if args.reason and not (args.decline or args.back):
        raise ClaudeError('ws claude: --reason goes with --decline or --back')
    if args.by and not args.take:
        raise ClaudeError('ws claude: --by goes with --take')
    if args.hook:
        from . import hooks
        said = hooks.on_requests(place, stdin_text())
        if said:
            say(said)
        return 0
    if args.list:
        say(requests.listing(place, args.json))
        return 0
    if args.check and not args.prune:
        raise ClaudeError('ws claude request: --check goes with --prune')
    if args.prune:
        count = requests.prune(place, dry=args.check)
        say(f"{count} closed request(s) past {requests.closed_kept_days(place)} day(s) "
            f"{'to delete' if args.check else 'deleted'}")
        return 0
    for action in ('done', 'decline', 'take', 'back'):
        if getattr(args, action):
            say(requests.close(place, getattr(args, action), action, args.reason, args.by))
            return 0
    if not args.session or args.text is None:
        raise ClaudeError('ws claude: usage: ws claude request <session> "<text>" [--now] (or --list, --done <id>)')
    say(requests.ask(place, args.session, stdin_text if args.text == '-' else args.text, args.now, args.queue))
    return 0


def cmd_handoff(place: Place, args) -> int:
    from . import handoffs
    actions = [a for a in ('take', 'back', 'decline', 'list') if getattr(args, a)]
    if len(actions) != 1:
        raise ClaudeError('ws claude handoff: give one of --list, --take, --back, --decline')
    if args.reason and not (args.decline or args.back):
        raise ClaudeError('ws claude handoff: --reason goes with --decline or --back')
    if args.list:
        say(handoffs.listing(place, args.json))
        return 0
    action = actions[0]
    say(handoffs.change(place, getattr(args, action), action, args.reason, args.by))
    return 0


def cmd_scope(place: Place, args) -> int:
    from . import scope
    say(*scope.change(place, args))
    return 0


def cmd_brief(place: Place, args) -> int:
    from . import briefs
    from .registry import load
    if args.action == 'read':
        say(briefs.read_many(args.files))
        return 0
    said = briefs.command(place, load(place.registry_file), args)
    if said is not None:
        say(said)
    return 0


def cmd_peers(place: Place, args) -> int:
    from . import peers
    from .registry import load
    if args.hook:
        from . import hooks
        said = hooks.on_peers(place, stdin_text())
        if said:
            say(said)
        return 0
    registry = load(place.registry_file)
    if args.session:
        from . import sessions
        session_id = sessions.find(place, args.session).id
    else:
        session_id = place.env('CLAUDE_CODE_SESSION_ID')
    if not session_id:
        raise ClaudeError('ws claude: name a session (or run this from inside one)')
    say(peers.describe(place, session_id, registry)[0])
    return 0


def cmd_inbox(place: Place, args) -> int:
    from . import inbox
    inbox.serve(place, args.session_id)
    return 0


def cmd_resume(place: Place, args) -> int:
    from . import fork
    return run_exec(place, fork.resume(place, args.session, args.claude_args))


def cmd_context(place: Place, args) -> int:
    from . import context
    say(*context.report(place, args.session, args.all))
    return 0


def cmd_remove(place: Place, args) -> int:
    from . import cleanup
    say(cleanup.remove(place, args.session, args.yes, confirm))
    return 0


def cmd_rename(place: Place, args) -> int:
    from . import names, sessions
    from .registry import load, lock, save
    with lock(place.registry_file):
        registry = load(place.registry_file)
        say(names.rename(place, registry, place.project, args.old, args.new, sessions.running(place)))
        save(registry, place.registry_file)
    return 0


def cmd_relocate(place: Place, args) -> int:
    from . import relocate
    relocate.relocate(place, args.old_root, args.new_root, args.dry_run, args.rename_sessions, say)
    return 0


def cmd_prune(place: Place, args) -> int:
    from . import cleanup
    if args.done:
        cleanup.prune_done(place, args.yes, confirm, say)
    else:
        cleanup.prune(place, args.days, args.yes, confirm, say)
    return 0


# ----- main -----------------------------------------------------------------------------------------------------------

def main(context, argv: list[str]) -> int:
    """`ws claude <argv>`: the exit code; argparse's own exits (help, a wrong use: 2) included."""
    text.TTY = sys.stdout.isatty()
    events.QUEUED.clear()
    place = Place.of(context)
    anywhere = argv[:1] in (['list'], ['ls']) and '--all' in argv[1:]
    if not place.found and argv and argv[0] not in ('-h', '--help', 'relocate') and not anywhere:
        print('ws claude: no active workspace (ws activate <name>, or ws -C <name> claude ...)', file=sys.stderr)
        return 1
    top = parser()
    try:
        args, extra = top.parse_known_args(argv)
        if extra and args.command not in ('fork', 'resume'):
            top.error(f'unrecognized arguments: {" ".join(extra)}')
    except SystemExit as stop:
        return stop.code if isinstance(stop.code, int) else 1
    args.claude_args = [arg for arg in extra if arg != '--']
    if not args.command:
        top.print_help()
        return 0
    try:
        return args.func(place, args)
    except ClaudeError as error:
        sys.stdout.flush()
        print(error, file=sys.stderr)
        return 1
