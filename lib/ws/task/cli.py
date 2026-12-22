"""`ws task`: the command line of ws.task, and the dispatch. Only this module prints: a read prints its text, or its
JSON with --json; a write prints one line, or with --json the object it wrote; a refusal goes to stderr with exit 1, a
wrong use exits 2.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import TaskError, actions, approvals, asks, diff, prs, store, views, waits, worktrees
from ..claude.place import ClaudeError, Place

DESCRIPTION = """Tasks above forks: one goal with acceptance criteria, split into subtasks that forks do, and an
inbox where the user approves the work at four gates (G0 spec, G1 decomposition, G2 contracts, G3 integration).

A task is the folder tasks/<package>/<name>/ (the role `task`) with task.md, subtasks/s<N>.md, decisions/d<N>.md,
inbox/i<N>.md and reviews/r<N>.md; only ws task writes their front matter. <task> is <package>/<name>, or <name>
alone when it is unique in the workspace; -C <workspace> reaches another one. A fork works on a subtask with
`ws claude fork <entrypoint> <topic> --task <task> --subtask s<N>` (--lead for the task's lead).
"""


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(prog='ws task', description=DESCRIPTION,
                                  formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = top.add_subparsers(dest='command', metavar='<command>')

    def command(parent, name, help_text, func, read=False):
        sub = parent.add_parser(name, help=help_text)
        sub.add_argument('--json', action='store_true',
                         help='print JSON (doc/claude-code.md, "Tasks")' if read else 'print the object written as JSON')
        sub.set_defaults(func=func)
        return sub

    sub = command(commands, 'new', 'write task.md of a new task, status spec', cmd_new)
    sub.add_argument('name')
    sub.add_argument('--package', required=True, help='the package it mostly changes, or the workspace')
    sub.add_argument('--goal', required=True, help='one line')
    sub.add_argument('--accept', action='append', metavar='CRITERION', help='an acceptance criterion (repeat)')

    sub = command(commands, 'list', "the workspace's tasks", cmd_list, read=True)
    sub.add_argument('--all', action='store_true', help='every workspace ws ls finds')

    sub = command(commands, 'show', 'a task: task.md, plan, subtasks, decisions, inbox, reviews, forks', cmd_show,
                  read=True)
    sub.add_argument('task')

    sub = command(commands, 'close', 'drop a task before G3: status closed', cmd_close)
    sub.add_argument('task')
    sub.add_argument('--reason', help='one line: why')

    sub = command(commands, 'migrate', 'make the plain files of tasks made before trackable files trackable '
                  '(mdtrack init), so notes can be kept on them', cmd_migrate)
    sub.add_argument('task', nargs='?', help="default: every task of the workspace")

    criterion = commands.add_parser('criterion', help="change task.md's acceptance criteria (the user's)")
    actions_crit = criterion.add_subparsers(dest='action', metavar='<action>', required=True)
    for verb, help_text in (('add', 'a new criterion, the next a<N> (an id is never given twice)'),
                            ('set', 'the new text of a criterion'),
                            ('drop', 'drop a criterion: kept in task.md as dropped, out of every view')):
        sub = command(actions_crit, verb, help_text, cmd_criterion)
        sub.add_argument('task')
        if verb != 'add':
            sub.add_argument('criterion', metavar='a<N>')
        if verb != 'drop':
            sub.add_argument('text', help='one line')
        sub.add_argument('--item', metavar='i<N>', help='the open criterion item that proposed it: approved with it')

    subtask = commands.add_parser('subtask', help='propose, approve, park, assign or finish a subtask')
    actions_sub = subtask.add_subparsers(dest='action', metavar='<action>', required=True)
    sub = command(actions_sub, 'propose', 'a new subtask, proposed, with the inbox item that decides it', cmd_propose)
    sub.add_argument('task')
    sub.add_argument('--title', required=True)
    sub.add_argument('--why', required=True, help='why it is needed, one line')
    sub.add_argument('--parent', metavar='s<N>', help="the subtask it grew from (default: the proposing fork's)")
    sub.add_argument('--paths', nargs='+', metavar='GLOB', help="its bounds, relative to the workspace (default: the "
                     "parent's)")
    sub.add_argument('--test', metavar='COMMAND', help="the command that tests its bounds, run from the workspace root "
                     "by its fork's stop hook (default: the parent's)")
    for verb, help_text in (('approve', "the lead's or the user's direct approval: active"),
                            ('park', 'set it aside: parked')):
        sub = command(actions_sub, verb, help_text, cmd_answer_subtask)
        sub.add_argument('task')
        sub.add_argument('subtask', metavar='s<N>')
        sub.add_argument('--note')
        if verb == 'approve':
            sub.add_argument('--test', metavar='COMMAND', help='set the command that tests its bounds')
    sub = command(actions_sub, 'assign', "the lead's or the user's: a fork owns the subtask (its `fork`), writes its "
                  'handoff notes and marks it done', cmd_assign)
    sub.add_argument('task')
    sub.add_argument('subtask', metavar='s<N>')
    sub.add_argument('--fork', required=True, metavar='SESSION', help="the fork's name or session id")
    sub = command(actions_sub, 'test', "the lead's or the user's: set the command that tests its bounds, run from the "
                  "workspace root by its fork's stop hook and in the review worktree by the reviewer", cmd_set_test)
    sub.add_argument('task')
    sub.add_argument('subtask', metavar='s<N>')
    sub.add_argument('test', metavar='COMMAND', help='one command line; "" removes it')
    sub = command(actions_sub, 'done', 'the owning fork (or the lead): its work is merged or handed back; refused '
                  'while a PR it records is open', cmd_subtask_done)
    sub.add_argument('task')
    sub.add_argument('subtask', metavar='s<N>')
    sub = command(actions_sub, 'pr', "the owning fork's (or the lead's): record the PRs the subtask waits for, in place "
                  'of those it had', cmd_subtask_pr)
    sub.add_argument('task')
    sub.add_argument('subtask', metavar='s<N>')
    sub.add_argument('pr', nargs='+', metavar='PR', help='<owner>/<name>#<n>, <package>#<n> (the owner from the origin '
                     'of src/<package>) or its URL; "" removes them')

    sub = command(commands, 'prs', "read the state of the subtasks' PRs with gh and record it; a merging task with none "
                  'open is done', cmd_prs)
    sub.add_argument('task')

    decision = commands.add_parser('decision', help="record a lead's reversible decision")
    actions_dec = decision.add_subparsers(dest='action', metavar='<action>', required=True)
    sub = command(actions_dec, 'add', 'write decisions/d<N>.md', cmd_decision)
    sub.add_argument('task')
    sub.add_argument('--title', required=True)
    sub.add_argument('--subtask', metavar='s<N>')

    review = commands.add_parser('review', help="record a reviewer's report")
    actions_rev = review.add_subparsers(dest='action', metavar='<action>', required=True)
    sub = command(actions_rev, 'add', 'write reviews/r<N>.md: the verdict, the criteria met, the findings', cmd_review)
    sub.add_argument('task')
    sub.add_argument('--subtask', required=True, metavar='s<N>', help='the subtask reviewed')
    sub.add_argument('--range', required=True, metavar='[REPO@]BASE..HEAD', help='the diff reviewed')
    sub.add_argument('--verdict', required=True, choices=store.VERDICTS)
    sub.add_argument('--criterion', action='append', default=[], metavar='a<N>=met|unmet|unknown',
                     help="an acceptance criterion of task.md and whether the diff meets it (repeat)")
    sub.add_argument('--finding', action='append', default=[], metavar='JSON',
                     help='{"severity": "high|medium|low", "file": "<path>", "issue": "<what>", "confirmed": '
                          'true|false} (repeat)')
    sub.add_argument('--item', metavar='i<N>', help="the inbox item it is evidence for: added to the item's evidence")
    sub.add_argument('--text', help='the report\'s text ("-" reads stdin)')
    sub = command(actions_rev, 'run', "run a command in a review worktree's sandbox: the machine read-only but the "
                  'worktree, a scratch HOME and /tmp; its exit code', cmd_review_run)
    sub.add_argument('--worktree', metavar='PATH', help='the review worktree (default: the one the folder lies in)')
    sub.add_argument('argv', nargs=argparse.REMAINDER, metavar='COMMAND',
                     help='one shell command line, or a program and its arguments')
    sub = command(actions_rev, 'prepare', "a detached worktree at the head of a subtask's range, in "
                  'scratchpads/<package>/, where the reviewer reruns the tests; prints its path and the test command',
                  cmd_review_prepare)
    sub.add_argument('task')
    sub.add_argument('subtask', metavar='s<N>', nargs='?')
    sub.add_argument('--range', metavar='REPO@BASE..HEAD', help='the diff reviewed (repo relative to the workspace)')
    sub.add_argument('--clean', action='store_true', help="remove the task's review worktrees (of one subtask, with "
                     's<N>) instead')

    sub = command(commands, 'ask', "a read-only question on an item's diff, answered by the explainer subagent; "
                  'it stays in inbox/<item>/asks/ and reaches no session', cmd_ask)
    sub.add_argument('task')
    sub.add_argument('item', metavar='i<N>')
    on = sub.add_mutually_exclusive_group()
    on.add_argument('--line', metavar='FILE:[-]N', help='a line of the new file, or -N a removed line of the old one')
    on.add_argument('--file', metavar='FILE', help='a whole file of the diff')
    sub.add_argument('question')
    sub = command(commands, 'asks', "the asks of a task's items, or of one item, oldest first", cmd_asks, read=True)
    sub.add_argument('task')
    sub.add_argument('item', metavar='i<N>', nargs='?')

    wait = commands.add_parser('wait', help='a task fork waiting on the user in its own session (the hook task-wait.py)')
    actions_wait = wait.add_subparsers(dest='action', metavar='<action>', required=True)
    sub = command(actions_wait, 'clear', "remove a session's wait: a refusal the user will not approve, an ended wait "
                  'the user will not resume', cmd_wait_clear)
    sub.add_argument('task')
    sub.add_argument('session', help="the fork's name or session id")

    inbox = commands.add_parser('inbox', help='the items waiting for the user')
    actions_in = inbox.add_subparsers(dest='action', metavar='<action>', required=True)
    sub = command(actions_in, 'add', 'open an item: a gate, a contract change, a proposal, a decision '
                  'batch, an approval of commands',
                  cmd_inbox_add)
    sub.add_argument('task')
    sub.add_argument('--type', required=True, choices=store.ITEM_TYPES)
    sub.add_argument('--title', required=True)
    sub.add_argument('--gate', choices=list(store.GATES), help='with --type gate')
    sub.add_argument('--blocks', nargs='+', default=[], metavar='ID', help='subtasks, gates or all')
    sub.add_argument('--refs', nargs='+', default=[], metavar='ID', help='what it decides: subtasks, decisions, '
                     'contracts')
    sub.add_argument('--evidence', nargs='+', default=[], metavar='PATH',
                     help='relative to the task folder or the workspace')
    sub.add_argument('--supersedes', metavar='i<N>', help='the item answered with changes that this one replaces (of '
                     'the same type and gate; a gate answered with changes takes its next item only so)')
    sub.add_argument('--text', help='what the item asks, a few lines ("-" reads stdin; default: the title)')
    sub.add_argument('--range', metavar='REPO@BASE..HEAD', help='the diff it is about (repo relative to the workspace)')
    sub.add_argument('--for', dest='who', metavar='s<N>|lead', help='with --type approval: whose fork runs the '
                     'commands')
    sub.add_argument('--command', dest='commands', action='append', default=[], metavar='LINE',
                     help='with --type approval: one exact command line (repeat); a force-push is '
                     + approvals.PINNED)
    sub = command(actions_in, 'list', 'the open items, gates first, then by what they block; then the items answered '
                  'with changes that no item supersedes yet (with the lead)', cmd_inbox_list, read=True)
    sub.add_argument('--all', action='store_true', help='every workspace ws ls finds')
    sub = command(actions_in, 'diff', "an item's range as hunks, each line with its old and new numbers",
                  cmd_inbox_diff, read=True)
    sub.add_argument('task')
    sub.add_argument('item', metavar='i<N>')
    for verb, help_text in (('approve', 'approve an item (and veto decisions of a batch)'),
                            ('changes', 'ask for changes, with a note or comments (a new item supersedes this one)'),
                            ('park', 'set an item aside')):
        sub = command(actions_in, verb, help_text, cmd_inbox_answer)
        sub.add_argument('task')
        sub.add_argument('item', metavar='i<N>')
        sub.add_argument('--note', help='the summary for the lead')
        sub.add_argument('--comment', action='append', default=[], metavar='FILE[:[-]N]=TEXT',
                         help="a review comment on a line of the item's diff: <file>:<n> a line of the new file, "
                              '<file>:-<n> a removed line, <file> alone the whole file (repeat)')
        sub.add_argument('--from-ask', action='append', default=[], metavar='N=a<N>',
                         help='the comment n (counted from 1) was turned from that ask: the request quotes its '
                              'question (repeat)')
        if verb == 'approve':
            sub.add_argument('--veto', action='append', default=[], metavar='d<N>',
                             help='a decision of the batch to veto')
    return top


# ----- the terminal ---------------------------------------------------------------------------------------------------

def say(text: str) -> None:
    print(text)


def warn(text: str) -> None:
    sys.stdout.flush()
    print(text, file=sys.stderr)


def dump(obj) -> str:
    return json.dumps(obj, indent=2, ensure_ascii=False)


def written(args, result: actions.Result) -> int:
    for warning in result.warnings:
        warn(warning)
    say(dump({'version': views.VERSION, **result.obj}) if args.json else result.line)
    return 0


def places(place: Place, every: bool) -> list[Place]:
    return [place.at(root) for root in place.workspaces()] if every else [place]


# ----- the commands ---------------------------------------------------------------------------------------------------

def cmd_new(place: Place, args) -> int:
    return written(args, actions.new(place, args.name, args.package, args.goal, args.accept or []))


def cmd_list(place: Place, args) -> int:
    tasks = [t for p in places(place, args.all) for t in store.every(p)]
    shown = views.listing(tasks)
    if args.json:
        say(dump(shown))
    else:
        say('\n'.join(views.task_line(t) for t in shown['tasks']) or 'no tasks; start one with: ws task new <name> '
            '--package <p> --goal "<line>"')
    return 0


def cmd_show(place: Place, args) -> int:
    task = store.find(place, args.task)
    shown = views.show(task)
    if not args.json:   # a tool polls the JSON, which keeps the states last recorded
        for error in prs.look(task, shown):
            warn(error)
    say(dump(shown) if args.json else views.show_text(shown))
    return 0


def cmd_close(place: Place, args) -> int:
    return written(args, actions.close(store.find(place, args.task), args.reason))


def cmd_migrate(place: Place, args) -> int:
    tasks = [store.find(place, args.task)] if args.task else store.every(place)
    done = [actions.migrate(task) for task in tasks]
    if args.json:
        say(dump({'version': views.VERSION, 'tasks': [result.obj for result in done]}))
    else:
        say('\n'.join(result.line for result in done) or 'no tasks')
    return 0


def cmd_propose(place: Place, args) -> int:
    return written(args, actions.propose(store.find(place, args.task), args.title, args.why, args.parent, args.paths,
                                          args.test))


def cmd_answer_subtask(place: Place, args) -> int:
    return written(args, actions.answer_subtask(store.find(place, args.task), args.subtask, args.action, args.note,
                                                 getattr(args, 'test', None)))


def cmd_criterion(place: Place, args) -> int:
    return written(args, actions.change_criteria(store.find(place, args.task), args.action,
                                                 getattr(args, 'criterion', None), getattr(args, 'text', None),
                                                 args.item))


def cmd_assign(place: Place, args) -> int:
    return written(args, actions.assign(store.find(place, args.task), args.subtask, args.fork))


def cmd_set_test(place: Place, args) -> int:
    return written(args, actions.set_test(store.find(place, args.task), args.subtask, args.test))


def cmd_subtask_done(place: Place, args) -> int:
    return written(args, actions.subtask_done(store.find(place, args.task), args.subtask))


def cmd_subtask_pr(place: Place, args) -> int:
    return written(args, prs.record(store.find(place, args.task), args.subtask, args.pr))


def cmd_prs(place: Place, args) -> int:
    return written(args, prs.check(store.find(place, args.task)))


def cmd_decision(place: Place, args) -> int:
    return written(args, actions.add_decision(store.find(place, args.task), args.title, args.subtask))


def cmd_review(place: Place, args) -> int:
    text = sys.stdin.read() if args.text == '-' else args.text
    return written(args, actions.add_review(store.find(place, args.task), args.subtask, args.range, args.verdict,
                                            args.criterion, args.finding, args.item, text))


def cmd_review_run(place: Place, args) -> int:
    argv = args.argv[1:] if args.argv[:1] == ['--'] else args.argv
    return worktrees.run(argv, Path.cwd(), args.worktree)


def cmd_review_prepare(place: Place, args) -> int:
    task = store.find(place, args.task)
    if args.clean:
        if args.range:
            warn('ws task review prepare: --clean takes no --range')
            return 2
        return written(args, worktrees.clean(task, args.subtask))
    if not args.subtask or not args.range:
        warn('ws task review prepare: give s<N> and --range <repo path>@<base>..<head> (or --clean)')
        return 2
    return written(args, worktrees.prepare(task, args.subtask, args.range))


def cmd_inbox_add(place: Place, args) -> int:
    text = sys.stdin.read() if args.text == '-' else args.text
    return written(args, actions.add_item(store.find(place, args.task), args.type, args.title, args.gate, args.blocks,
                                          args.refs, args.evidence, args.supersedes, text, args.range, args.who,
                                          args.commands))


def cmd_inbox_list(place: Place, args) -> int:
    tasks = [t for p in places(place, args.all) for t in store.every(p)]
    found, waiting = views.open_items(tasks), waits.of_tasks(tasks)
    if args.json:
        say(dump({'version': views.VERSION, 'items': found, 'waits': waiting}))
    else:
        say(views.inbox_text(found, waiting))
    return 0


def cmd_wait_clear(place: Place, args) -> int:
    line, removed = waits.clear(store.find(place, args.task), args.session)
    say(dump({'version': views.VERSION, 'removed': removed}) if args.json else line)
    return 0


def cmd_inbox_diff(place: Place, args) -> int:
    task = store.find(place, args.task)
    shown = diff.of_item(task, args.item, actions.item_fields(task, args.item, 'diff')[0])
    say(dump(shown) if args.json else diff.text(shown))
    return 0


def cmd_ask(place: Place, args) -> int:
    asked = asks.ask(store.find(place, args.task), args.item, args.line, args.file, args.question)
    say(dump({'version': views.VERSION, **asked.obj}) if args.json else asks.text(asked.obj))
    if asked.error:
        warn(asked.error)
        return 1
    return 0


def cmd_asks(place: Place, args) -> int:
    found = asks.listing(store.find(place, args.task), args.item)
    if args.json:
        say(dump(found))
    else:
        say('\n'.join(asks.text(a) for a in found['asks']) or 'no asks')
    return 0


def cmd_inbox_answer(place: Place, args) -> int:
    if args.action == 'changes' and not (args.note or '').strip() and not args.comment:
        warn('ws task inbox changes: --note or --comment says what to change')
        return 2
    return written(args, actions.answer(store.find(place, args.task), args.item, args.action, args.note,
                                        getattr(args, 'veto', []), args.comment, args.from_ask))


# ----- main -----------------------------------------------------------------------------------------------------------

def main(context, argv: list[str]) -> int:
    """`ws task <argv>`: the exit code; argparse's own exits (help, a wrong use: 2) included."""
    place = Place.of(context)
    anywhere = argv[:1] == ['list'] or argv[:2] == ['inbox', 'list']
    if not place.found and argv and argv[0] not in ('-h', '--help') and not (anywhere and '--all' in argv):
        print('ws task: no active workspace (ws activate <name>, or ws -C <name> task ...)', file=sys.stderr)
        return 1
    top = parser()
    try:
        args = top.parse_args(argv)
    except SystemExit as stop:
        return stop.code if isinstance(stop.code, int) else 1
    if not args.command:
        top.print_help()
        return 0
    try:
        command = ' '.join(['ws task', args.command] + ([args.action] if getattr(args, 'action', None) else []))
        with store.running(command, place.context.environ):   # the message of the rounds its writes record
            return args.func(place, args)
    except (TaskError, ClaudeError) as error:
        sys.stdout.flush()
        print(error, file=sys.stderr)
        return 1
