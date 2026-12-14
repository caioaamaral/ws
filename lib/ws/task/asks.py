"""The review page's asks (`ws task ask`, `ws task asks`): read-only questions on an inbox item's diff, answered by the
explainer subagent, kept apart from the review (the package's ADR 0003, D10).

An ask is `inbox/<item>/asks/a<N>.md` (kind `ask`): the question and where it points in the front matter, the
explainer's answer below it. Its number is taken with O_EXCL and each write is a temporary file renamed over it under
the task folder's lock, like every task file; the lock is not held while the explainer runs. The explainer is
`claude -p --agent ws:explainer` with the tools Read, Grep and Glob only and no session kept, run from the workspace
root with `WS_EXPLAINER=1` (its hook, `explainer-guard.py`, refuses every other tool) and without the task fork's
variables. It is given the item's range, the hunk around the line, `task.md`, the subtask files the item refers to
(without their handoff notes) and `contracts/`: never a transcript, a handoff or another ask. `WS_EXPLAINER_CLAUDE`
replaces the `claude` command (the tests' stub), `WS_ASK_TIMEOUT` the 300 s it may take.

An ask sends no request and changes no other file: nothing of it reaches the lead or a worker unless the user turns
it into a review comment (`--from-ask`), which quotes its question only.
"""
from __future__ import annotations

import os
import re
import shlex
import signal
import string
import subprocess

from . import TaskError, diff, store, views
from .store import Task
from ..claude.text import now_iso

ASK_FIELDS = ('kind', 'id', 'task', 'item', 'file', 'line', 'side', 'question', 'status', 'error', 'created',
              'answered')
ASK_STATES = ('pending', 'answered', 'failed')
TOOLS = 'Read,Grep,Glob'
AGENT = 'ws:explainer'
TIMEOUT = 300
# What a task fork's session passes to its commands and the explainer must not inherit.
DROPPED = ('WS_TASK', 'WS_SUBTASK', 'CLAUDE_CODE_SESSION_ID', 'CLAUDE_ENV_FILE', 'CLAUDECODE',
           'CLAUDE_CODE_ENTRYPOINT', 'WS_SESSION_NAME')
LINE = re.compile(r'(?P<file>.+):(?P<line>-?\d+)\Z')


class Asked:
    """What `ws task ask` prints: the ask's object, and the reason when it failed (exit 1)."""

    def __init__(self, obj: dict, error: str | None):
        self.obj, self.error = obj, error


# ----- reading --------------------------------------------------------------------------------------------------------

def normal(question: str) -> str:
    """A question as `repeats` compares it: lower case, without punctuation or spaces at the ends."""
    return (question or '').lower().strip(string.punctuation + string.whitespace)


def answer_of(body: str) -> str:
    """The text below the `## Answer` line."""
    match = re.search(r'^## Answer[ \t]*\n(.*)\Z', body or '', re.M | re.S)
    return match[1].strip() if match else ''


def every(task: Task) -> list[tuple[str, str, dict, str]]:
    """(item, ask, fields, body) of every ask of the task, item by item, in number order."""
    out = []
    for iid in task.ids('i'):
        folder = task.asks_folder(iid)
        for aid in store.numbered(folder, 'a'):
            try:
                fields, body = store.read(folder / f'{aid}.md')
            except Exception:
                continue
            out.append((iid, aid, fields, body))
    return out


def ask_object(task: Task, iid: str, aid: str, fields: dict, body: str, found) -> dict:
    """An ask as `ws task asks --json` gives it; `found` is every() of its task, for `repeats`."""
    key = normal(str(fields.get('question') or ''))
    status = fields.get('status') if fields.get('status') in ASK_STATES else 'pending'
    line = fields.get('line')   # the front matter gives a number back as its text
    line = int(line) if isinstance(line, int) or (isinstance(line, str) and line.isdigit()) else None
    return {
        'id': aid,
        'task': task.id,
        'item': iid,
        'file': fields.get('file') or None,
        'line': line,
        'side': (fields.get('side') if fields.get('side') in ('new', 'old') else 'new') if fields.get('file') else None,
        'question': str(fields.get('question') or ''),
        'answer': (answer_of(body) or None) if status == 'answered' else None,
        'status': status,
        'error': fields.get('error') or None,
        'created': fields.get('created'),
        'answered': fields.get('answered') or None,
        'repeats': [f'{other}/{other_aid}' for other, other_aid, other_fields, _ in found
                    if other != iid and key and normal(str(other_fields.get('question') or '')) == key],
        'path': str(task.asks_folder(iid) / f'{aid}.md'),
    }


def kept_out(task: Task) -> str | None:
    """Why the session running this command may not read the asks: it is a fork on a task (`WS_TASK` in its
    environment, or a task in its registry entry), the lead or a worker, or a subagent of one; None for the user's
    own shell and the window."""
    place = task.place
    if place.env('WS_TASK'):
        return f"a fork on the task {place.env('WS_TASK')} (WS_TASK)"
    from .actions import caller_fork
    fork = caller_fork(place)
    if fork.get('task'):
        return f"a fork on the task {fork['task']} ({fork.get('name') or 'this session'})"
    return None


def visible(task: Task) -> dict[str, list[dict]]:
    """by_item() for the user and the window; {} for a task fork, whose items show no asks."""
    return {} if kept_out(task) else by_item(task)


def refuse_forks(task: Task, verb: str) -> None:
    why = kept_out(task)
    if why:
        raise TaskError(f"ws task {verb}: the asks are the user's and stay apart from the review; {why} neither asks "
                        'nor reads them. Ask the user, or the lead (SendMessage), instead.')


def by_item(task: Task) -> dict[str, list[dict]]:
    """Every ask of the task as its objects, by item, oldest first."""
    found = every(task)
    out: dict[str, list[dict]] = {}
    for iid, aid, fields, body in found:
        out.setdefault(iid, []).append(ask_object(task, iid, aid, fields, body, found))
    for objects in out.values():
        objects.sort(key=lambda a: (a['created'] or '', store.number(a['id'])))
    return out


def listing(task: Task, iid: str | None) -> dict:
    """`ws task asks <task> [<item>] --json`: the asks of the task, or of one item, oldest first."""
    refuse_forks(task, 'asks')
    if iid is not None:
        item_check(task, iid, 'asks')
    found = [a for item, objects in by_item(task).items() if iid in (None, item) for a in objects]
    found.sort(key=lambda a: (a['created'] or '', store.number(a['item']), store.number(a['id'])))
    return {'version': views.VERSION, 'asks': found}


# ----- asking ---------------------------------------------------------------------------------------------------------

def item_check(task: Task, iid: str, verb: str) -> tuple[dict, str]:
    if not re.fullmatch(r'i\d+', iid or '') or not task.has(iid):
        raise TaskError(f'ws task {verb}: {task.id} has no item {iid}')
    return store.read(task.path(iid))


def where(line: str | None, file: str | None) -> tuple[str | None, int | None, str | None]:
    """(file, line, side) of --line <file>:<n> | <file>:-<n>, or --file <file>; all None for the whole item."""
    if line is not None:
        match = LINE.match(line)
        if not match or not match['file'].strip() or int(match['line']) == 0:
            raise TaskError(f'ws task ask: --line {line!r} is <file>:<n>, or <file>:-<n> for a removed line')
        number = int(match['line'])
        return match['file'].strip(), abs(number), 'old' if number < 0 else 'new'
    if file is not None:
        if not file.strip():
            raise TaskError('ws task ask: --file names a file of the diff')
        return file.strip(), None, 'new'
    return None, None, None


def context(task: Task, iid: str, item: dict, files: list[dict] | None, repo, commits: str | None,
            name: str | None, line: int | None, side: str | None, question: str) -> str:
    """The explainer's prompt: the item's range, the hunk around the line (the file's hunks for a whole file, the list
    of files for the whole item), task.md, the subtask files the item refers to without their handoff notes, and
    contracts/. Nothing else: no transcript, no handoff, no other ask."""
    parts = [f'A question on the change under review in the inbox item {iid} ("{item.get("title") or ""}") of the '
             f'task {task.id}. The workspace root is {task.place.root}.']
    if commits:
        parts.append(f'The change: `git -C {repo} diff {commits}`.')
    if files is not None:
        listed = [f"- {f['status']} {f['file']}" + (f" (from {f['old_file']})" if f['old_file'] else '')
                  + (' (binary)' if f['binary'] else f" (+{f['added']} -{f['removed']})") for f in files]
        parts.append('Files changed:\n' + '\n'.join(listed or ['(none)']))
    if name:
        entry, hunk = diff.hunk_at(files or [], name, line, side or 'new')
        if line is None:
            parts.append(f'The question is on the whole file `{name}`.')
            if entry and entry['hunks']:
                parts.append('Its hunks:\n\n```diff\n' + '\n'.join(diff.hunk_text(h) for h in entry['hunks'])
                             + '\n```')
        else:
            said = f'line {line} of the new file' if side == 'new' else f'the removed line {line} of the old file'
            parts.append(f'The question is on `{name}`, {said}.')
            if hunk:
                parts.append('The hunk around it:\n\n```diff\n' + diff.hunk_text(hunk) + '\n```')
    else:
        parts.append('The question is on the whole change.')
    parts.append(f'`task.md`:\n\n{store.split(task.file.read_text())[0].strip()}')
    refs = [str(r) for r in views.as_list(item.get('refs')) + views.as_list(item.get('blocks'))]
    for sid in dict.fromkeys(r for r in refs if re.fullmatch(r's\d+', r) and task.has(r)):
        text = store.split(task.path(sid).read_text())[0]
        text = re.sub(r'^## Handoff notes[ \t]*\n.*?(?=^## |\Z)', '', text, flags=re.M | re.S).strip()
        parts.append(f'`subtasks/{sid}.md` (its handoff notes left out):\n\n{text}')
    folder = task.folder / 'contracts'
    for path in sorted(folder.glob('*.md')) if folder.is_dir() else []:
        parts.append(f'`contracts/{path.name}`:\n\n{path.read_text().strip()}')
    parts.append(f'The question:\n\n{question.strip()}')
    return '\n\n'.join(parts) + '\n'


def command(task: Task, repo) -> list[str]:
    given = task.place.env('WS_EXPLAINER_CLAUDE') or 'claude'
    argv = shlex.split(given) + ['-p', '--agent', AGENT, '--tools', TOOLS, '--allowed-tools', TOOLS,
                                 '--no-session-persistence', '--output-format', 'text']
    if repo is not None and not str(repo).startswith(str(task.place.root) + os.sep):
        argv += ['--add-dir', str(repo)]
    return argv


def explain(task: Task, path, prompt: str, repo) -> tuple[str | None, str | None]:
    """Runs the explainer: (its answer, None), or (None, the reason it failed)."""
    environ = task.place.child_environ(WS_EXPLAINER='1', WS_ASK_FILE=str(path))
    for name in DROPPED:
        environ.pop(name, None)
    try:
        timeout = float(task.place.env('WS_ASK_TIMEOUT') or TIMEOUT)
    except ValueError:
        timeout = TIMEOUT
    argv = command(task, repo)
    try:
        process = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   text=True, cwd=str(task.place.root), env=environ, start_new_session=True)
    except OSError as error:
        return None, f'the explainer did not start ({argv[0]}: {error.strerror or error})'
    try:
        out, err = process.communicate(prompt, timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except OSError:
            pass
        process.communicate()
        return None, f'the explainer gave no answer within {timeout:g} s (WS_ASK_TIMEOUT)'
    if process.returncode:
        reason = (err or out or '').strip().splitlines()
        return None, f"the explainer failed (exit {process.returncode}): {reason[-1] if reason else 'no output'}"
    if not out.strip():
        return None, 'the explainer gave an empty answer'
    return out.strip(), None


def ask(task: Task, iid: str, line: str | None, file: str | None, question: str) -> Asked:
    """`ws task ask`: writes the question `pending`, runs the explainer without the lock, writes its answer
    (`answered`) or the reason (`failed`)."""
    refuse_forks(task, 'ask')
    if not (question or '').strip():
        raise TaskError('ws task ask: the question is empty')
    name, number, side = where(line, file)
    item, _ = item_check(task, iid, 'ask')
    found = diff.parse_range(task, item.get('range'))
    repo, commits = found if found else (None, None)
    files = None
    if found:
        try:
            files = diff.read(repo, commits)
        except TaskError as error:
            if name:
                raise TaskError(str(error).replace('inbox diff', 'ask', 1))
    if name:
        if not found:
            raise TaskError(f'ws task ask: {iid} has no diff (no range): ask on the whole item, without --line or '
                            '--file')
        if not any(name in (f['file'], f['old_file']) for f in files or []):
            raise TaskError(f'ws task ask: {name} is not in the diff of {iid} (ws task inbox diff {task.id} {iid})')
    with store.locked(task.folder):
        aid, path = store.take(task.asks_folder(iid), 'a')
        fields = {'kind': 'ask', 'id': aid, 'task': task.id, 'item': iid, 'file': name, 'line': number,
                  'side': side, 'question': question.strip(), 'status': 'pending', 'error': None,
                  'created': now_iso(), 'answered': None}
        store.write(path, fields, '## Answer\n', ASK_FIELDS)
    prompt = context(task, iid, item, files, repo, commits, name, number, side, question)
    answer, error = explain(task, path, prompt, repo)
    with store.locked(task.folder):
        fields = store.read(path)[0]
        if answer is not None:
            fields.update(status='answered', error=None, answered=now_iso())
            store.write(path, fields, f'## Answer\n\n{answer}\n', ASK_FIELDS)
        else:
            fields.update(status='failed', error=error, answered=None)
            store.write(path, fields, '## Answer\n', ASK_FIELDS)
    found_all = every(task)
    obj = ask_object(task, iid, aid, *store.read(path), found_all)
    return Asked(obj, None if answer is not None else f'ws task ask: {aid} of {iid} failed: {error}')


# ----- the text forms -------------------------------------------------------------------------------------------------

def place_of(obj: dict) -> str:
    if not obj['file']:
        return 'the whole item'
    if obj['line'] is None:
        return obj['file']
    return f"{obj['file']}:{'-' if obj['side'] == 'old' else ''}{obj['line']}"


def text(obj: dict) -> str:
    lines = [f"{obj['item']}/{obj['id']}  {obj['status']}  {place_of(obj)}"
             + (f"  (also asked: {', '.join(obj['repeats'])})" if obj['repeats'] else ''),
             f"  Q: {' '.join(obj['question'].split())}"]
    if obj['answer']:
        lines += ['  A: ' + row if n == 0 else '     ' + row for n, row in enumerate(obj['answer'].splitlines())]
    if obj['error']:
        lines.append(f"  failed: {obj['error']}")
    return '\n'.join(lines)
