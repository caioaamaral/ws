"""Inbox items of type `approval`: the exact commands one fork asks the user's yes for, such as a force-push.

The item records the yes and grants no permission: the fork still meets Claude Code's usual prompt when it runs a
command. A worker sends its lead the commands, the lead opens the item, and the user approves it from outside Claude
Code. Each command is one simple command line, and a force-push names the commit it replaces and the commit it pushes,
so what is approved is that result and not whatever the branch holds later.
"""
from __future__ import annotations

import os
import re
import shlex

from . import TaskError, actions, store
from .store import Task
from ..claude import sessions
from ..claude.place import ClaudeError, Place

KIND = 'approval'
PINNED = ('git -C <dir> push --force-with-lease=<branch>:<full sha it replaces> <remote> '
          '<full sha it pushes>:refs/heads/<branch>')
LEASE = re.compile(r'--force-with-lease=(?P<branch>[^:]+):[0-9a-f]{40}\Z')


def forced(word: str) -> bool:
    """A `git push` word that overwrites the remote: an option, or a `+<refspec>`."""
    return (word.startswith(('--force', '--mirror', '+'))
            or bool(re.fullmatch(r'-[a-zA-Z]*f[a-zA-Z]*', word)))


def check_command(command: str) -> str:
    """The command, stripped; refused when it is not one simple command line, or is a force-push that does not name
    both commits."""
    command = (command or '').strip()
    wrong = f'ws task inbox add: --command {command!r}'
    if not command or re.search(r'[\n`$]', command):
        raise TaskError(f'{wrong} is one command line, written out (no variable or substitution)')
    lexer = shlex.shlex(command, posix=True, punctuation_chars=';&|()<>')
    lexer.whitespace_split = True
    lexer.commenters = ''
    try:
        words = list(lexer)
    except ValueError as error:
        raise TaskError(f'{wrong} does not parse: {error}')
    if any(set(word) <= set(';&|()<>') for word in words if word):
        raise TaskError(f'{wrong} is more than one simple command: give each its own --command, without ; && | or '
                        'redirections')
    names = [os.path.basename(word) for word in words]
    if 'git' in names and 'push' in words[names.index('git'):]:
        check_push(words[words.index('push', names.index('git')) + 1:], wrong)
    return command


def check_push(words: list[str], wrong: str) -> None:
    force = [word for word in words if forced(word)]
    if not force:
        return
    lease = LEASE.match(force[0])
    given = [word for word in words if not word.startswith('-')]
    if (len(force) != 1 or not lease or len(given) != 2
            or not re.fullmatch(rf'[0-9a-f]{{40}}:refs/heads/{re.escape(lease["branch"])}', given[1])):
        raise TaskError(f'{wrong}: a force-push names both commits: {PINNED}')


def fields(task: Task, who: str | None, commands: list[str]) -> dict:
    """The `fork` and `commands` of a new approval item; `who` is the subtask whose fork runs them, or `lead`."""
    if not who or not commands:
        raise TaskError('ws task inbox add: an approval names who runs the commands (--for s<N>|lead) and each '
                        "command (--command '<line>')")
    mine = actions.caller_fork(task.place)
    if mine.get('task') == task.id and mine.get('subtask'):
        raise TaskError('ws task inbox add: a worker sends its lead the exact commands and why (ws claude request '
                        '<lead>, or SendMessage); the lead opens the approval')
    if who == 'lead':
        fork = store.read(task.file)[0].get('lead')
    elif re.fullmatch(r's\d+', who):
        fork = actions.subtask_fields(task, who)[0].get('fork')
    else:
        raise TaskError(f'ws task inbox add: --for {who} is a subtask (s<N>) or lead')
    if not fork:
        raise TaskError(f'ws task inbox add: --for {who}: no fork holds it')
    return {'fork': fork, 'commands': [check_command(command) for command in commands]}


def in_claude(place: Place) -> bool:
    """True when this command runs inside a Claude Code session: its environment says so, or one of its parent
    processes is a running session, which an emptied environment does not hide."""
    if place.env('CLAUDE_CODE_SESSION_ID'):
        return True
    live = {str(info.get('pid')) for info in sessions.running(place).values()}
    pid = os.getpid()
    while live and pid and pid > 1:
        if str(pid) in live:
            return True
        pid = sessions.parent_pid(pid)
    return False


def check_user(task: Task, iid: str) -> None:
    if in_claude(task.place):
        raise TaskError(f"ws task inbox approve: {iid} is an approval, the user's alone: no Claude Code session "
                        'approves one. The user approves it in the Tasks view or in a terminal of their own')


def told(task: Task, iid: str, item: dict, state: str, note: str | None) -> list[str]:
    """What the fork that asked reads once the user answered."""
    commands = [f'  {command}' for command in item.get('commands') or []]
    if state == 'approved':
        lines = [f'Task {task.id}: the user approved {iid} ("{item.get("title")}"). Run these commands exactly as '
                 'written, once each; the usual permission prompt still comes, and its answer is final:', *commands,
                 'If one no longer fits (a commit moved, it fails), do not change it: ask for a new approval.']
    else:
        lines = [f'Task {task.id}: the user did not approve {iid} ("{item.get("title")}"): {state}. Do not run:',
                 *commands]
    return lines + ([f'Note: {note.strip()}'] if (note or '').strip() else [])


def tell_fork(task: Task, iid: str, item: dict, state: str, note: str | None,
              lead: str | None) -> tuple[str | None, list[str]]:
    """Sends the fork the answer as a request; nothing for the lead, whose own request carries it."""
    fork = item.get('fork')
    if not fork or fork == lead:
        return None, []
    from ..claude import requests
    try:
        return requests.ask(task.place, fork, '\n'.join(told(task, iid, item, state, note)), False, queue=True), []
    except ClaudeError as error:
        return None, [f'ws task: the answer is recorded, but {fork} got no request: {error}']


def lines(item: dict) -> list[str]:
    """The commands of an item as the text forms list them, under its line."""
    return [f"    {item['fork']} runs: {command}" for command in item.get('commands') or []]
