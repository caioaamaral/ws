"""The objects `ws task list|show --json` and `ws task inbox list --json` print, and their text forms.

The shapes are a contract with the WS Sessions Tasks view (doc/claude-code.md, "Tasks"): every object carries
`version` 1 at its top, times are UTC ISO 8601 with Z, paths are absolute. Add fields, never rename or drop one.
"""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

from . import store, waits
from .store import GATES, Task
from ..claude.place import Place

VERSION = 1


# ----- reading the files ----------------------------------------------------------------------------------------------

def gates_of(fields: dict) -> dict:
    """The four gates, each {name, status, item, at}, whatever the file holds of them."""
    given = fields.get('gates') if isinstance(fields.get('gates'), dict) else {}
    out = {}
    for gate, name in GATES.items():
        entry = given.get(gate) if isinstance(given.get(gate), dict) else {}
        out[gate] = {'name': entry.get('name') or name, 'status': entry.get('status') or 'pending',
                     'item': entry.get('item') or None, 'at': entry.get('at') or None}
    return out


def criteria_of(fields: dict) -> list[dict]:
    """Every acceptance criterion task.md holds, a dropped one too (`dropped`: when), as {id, text[, dropped]}."""
    found = fields.get('acceptance') if isinstance(fields.get('acceptance'), list) else []
    out = []
    for n, entry in enumerate(found, 1):
        if isinstance(entry, dict):
            out.append({'id': entry.get('id') or f'a{n}', 'text': entry.get('text') or ''})
            if entry.get('dropped'):
                out[-1]['dropped'] = entry['dropped']
        elif isinstance(entry, str):
            out.append({'id': f'a{n}', 'text': entry})
    return out


def acceptance_of(fields: dict) -> list[dict]:
    """The acceptance criteria in force, as {id, text}: the dropped ones left out."""
    return [{'id': c['id'], 'text': c['text']} for c in criteria_of(fields) if not c.get('dropped')]


def prs_of(fields: dict) -> list[dict]:
    """The pull requests a subtask records, as {ref, state}; the state is the last one `gh` gave (ws.task.prs)."""
    return [{'ref': str(pr['ref']), 'state': pr.get('state') if pr.get('state') in store.PR_STATES else 'open'}
            for pr in as_list(fields.get('prs')) if isinstance(pr, dict) and pr.get('ref')]


def open_prs(subtasks: list[tuple[str, dict, str]]) -> list[dict]:
    """The open PRs of the subtasks that are not parked, as {subtask, ref}."""
    return [{'subtask': sid, 'ref': pr['ref']} for sid, fields, _ in subtasks if fields.get('status') != 'parked'
            for pr in prs_of(fields) if pr['state'] == 'open']


def items(task: Task, prefix: str) -> list[tuple[str, dict, str]]:
    """(id, fields, body) of every item of one kind, in number order; a file that does not read is left out."""
    out = []
    for item_id in task.ids(prefix):
        try:
            fields, body = store.read(task.path(item_id))
        except Exception:
            continue
        out.append((item_id, fields, body))
    return out


def as_list(value) -> list:
    if value is None or value == '':
        return []
    return value if isinstance(value, list) else [value]


def section(body: str, title: str) -> str:
    """The text of a `## <title>` section, its HTML comments left out."""
    match = re.search(rf'^## {re.escape(title)}[ \t]*\n(.*?)(?=^## |\Z)', body, re.M | re.S)
    if not match:
        return ''
    return re.sub(r'<!--.*?-->', '', match[1], flags=re.S).strip()


# ----- the sessions ---------------------------------------------------------------------------------------------------

class Sessions:
    """The registry and the running sessions of a task's workspace, read once per command."""

    def __init__(self, place: Place):
        from ..claude import sessions
        from ..claude.registry import load
        self.registry = load(place.registry_file)
        try:
            self.live = sessions.running(place)
        except OSError:
            self.live = {}

    def by_name(self, name: str | None) -> tuple[str | None, dict | None]:
        for session_id, fork in self.registry['forks'].items():
            if name and fork.get('name') == name:
                return session_id, fork
        return None, None

    def session(self, name: str | None) -> dict | None:
        """{id, state} of the fork named, or None when no fork is named. state: running (busy), idle (idle or
        waiting for the user), stopped, done (scope --done), or none when the name is not in the registry."""
        if not name:
            return None
        session_id, fork = self.by_name(name)
        if not session_id:
            return {'id': None, 'state': 'none'}
        info = self.live.get(session_id)
        if info:
            state = 'running' if (info.get('status') or 'busy') == 'busy' else 'idle'
        elif (fork or {}).get('status') == 'done':
            state = 'done'
        else:
            state = 'stopped'
        return {'id': session_id, 'state': state}


# ----- the objects ----------------------------------------------------------------------------------------------------

def counts(subtasks: list[tuple[str, dict, str]]) -> dict:
    out = {state: 0 for state in store.SUBTASK_STATES}
    for _, fields, _ in subtasks:
        if fields.get('status') in out:
            out[fields['status']] += 1
    return out


def task_object(task: Task, full: bool = False) -> dict:
    """A task as `list --json` gives it; with `full`, also its acceptance criteria and body (`show --json`)."""
    fields, body = store.read(task.file)
    gates = gates_of(fields)
    subtasks = items(task, 's')
    every_item = items(task, 'i')
    open_items = sum(1 for _, f, _ in every_item if f.get('status') == 'open')
    place = task.place
    out = {
        'id': task.id,
        'workspace': place.name,
        'workspace_root': str(place.root),
        'package': task.package,
        'name': task.name,
        'path': str(task.folder),
        'file': str(task.file),
        'goal': fields.get('goal') or '',
        'lead': fields.get('lead') or None,
        'status': fields.get('status') or 'spec',
        'gates': gates,
        'next_gate': next((g for g, v in gates.items() if v['status'] != 'approved'), None),
        'subtasks': counts(subtasks),
        'inbox_open': open_items,
        'inbox_with_lead': len(owed(task, every_item)),
        'prs_open': open_prs(subtasks),
        'created': fields.get('created'),
    }
    if fields.get('done'):
        out['done'] = fields['done']
    if fields.get('closed'):
        out['closed'] = fields['closed']
        out['reason'] = fields.get('reason')
    if full:
        out['acceptance'] = acceptance_of(fields)
        out['body'] = body.strip()
    return out


def subtask_object(task: Task, item_id: str, fields: dict, body: str, known: Sessions | None) -> dict:
    return {
        'id': item_id,
        'title': fields.get('title') or '',
        'parent': fields.get('parent') or None,
        'fork': fields.get('fork') or None,
        'paths': as_list(fields.get('paths')),
        'test': fields.get('test') or None,
        'status': fields.get('status') or 'proposed',
        'why': fields.get('why') or '',
        'proposed_by': fields.get('proposed_by') or None,
        'item': fields.get('item') or None,
        'prs': prs_of(fields),
        'created': fields.get('created'),
        'notes': section(body, 'Handoff notes'),
        'path': str(task.path(item_id)),
        'session': known.session(fields.get('fork')) if known else None,
    }


def decision_object(task: Task, item_id: str, fields: dict, body: str) -> dict:
    return {'id': item_id, 'title': fields.get('title') or '', 'subtask': fields.get('subtask') or None,
            'status': fields.get('status') or 'taken', 'by': fields.get('by') or None, 'created': fields.get('created'),
            'text': re.sub(r'<!--.*?-->', '', re.sub(r'^# .*\n', '', body.strip() + '\n', count=1), flags=re.S).strip(),
            'path': str(task.path(item_id))}


def review_object(task: Task, item_id: str, fields: dict) -> dict:
    return {'id': item_id, 'item': fields.get('item') or None, 'subtask': fields.get('subtask') or None,
            'range': fields.get('range') or None, 'verdict': fields.get('verdict') or None,
            'criteria': as_list(fields.get('criteria')), 'findings': as_list(fields.get('findings')),
            'path': str(task.path(item_id))}


def blocked_count(fields: dict, subtasks: list[tuple[str, dict, str]]) -> int:
    """How many active or proposed subtasks an item holds back: `all`, a gate, or a gate item count every one."""
    waiting = [i for i, f, _ in subtasks if f.get('status') in ('active', 'proposed')]
    blocks = [str(b) for b in as_list(fields.get('blocks'))]
    if fields.get('type') == 'gate' or 'all' in blocks or any(b in GATES for b in blocks):
        return len(waiting)
    return sum(1 for b in dict.fromkeys(blocks) if b in waiting)


def diff_of(task: Task, text: str | None) -> dict | None:
    """The item's `range` (`<repo path>@<base>..<head>`, the path relative to the workspace or absolute) as
    {repo, range, files: [{file, added, removed}]}, by `git diff --numstat`; None without one, or when git fails."""
    if not text or '@' not in text:
        return None
    repo_text, _, commits = text.rpartition('@')
    repo = Path(repo_text) if Path(repo_text).is_absolute() else task.place.root / repo_text
    try:
        done = subprocess.run(['git', '-C', str(repo), 'diff', '--numstat', commits], capture_output=True, text=True,
                              timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if done.returncode:
        return None
    files = []
    for line in done.stdout.splitlines():
        added, removed, name = (line.split('\t', 2) + ['', ''])[:3]
        files.append({'file': name, 'added': int(added) if added.isdigit() else None,
                      'removed': int(removed) if removed.isdigit() else None})
    return {'repo': str(repo), 'range': commits, 'files': files}


def comments_of(fields: dict) -> list[dict]:
    """The review's comments an answer kept: each {file, line, side, text, from_ask}."""
    out = []
    for entry in as_list(fields.get('comments')):
        if isinstance(entry, dict) and entry.get('file'):
            out.append({'file': str(entry['file']), 'line': entry.get('line') if isinstance(entry.get('line'), int)
                        else None, 'side': 'old' if entry.get('side') == 'old' else 'new',
                        'text': str(entry.get('text') or ''), 'from_ask': entry.get('from_ask') or None})
    return out


def owed(task: Task, every_item: list[tuple[str, dict, str]] | None = None) -> set[str]:
    """The ids of the items `with_lead`: answered `changes`, the lead owing the user their next version. Not owed: an
    item another one supersedes, whichever side holds the link (an item answered before `--supersedes` existed may
    be named only by its successor's `supersedes`), and a gate's item once that gate is approved, by any item."""
    every_item = items(task, 'i') if every_item is None else every_item
    gates = gates_of(store.read(task.file)[0])
    superseded = {str(f['supersedes']) for _, f, _ in every_item if f.get('supersedes')}
    return {iid for iid, f, _ in every_item
            if f.get('status') == 'changes' and not f.get('superseded_by') and iid not in superseded
            and not (f.get('type') == 'gate' and gates.get(f.get('gate'), {}).get('status') == 'approved')}


def with_lead(task: Task, item_id: str, owed_ids: set[str] | None = None) -> bool:
    """An item answered `changes` that the lead still owes a next version of (`owed`, read once for a list)."""
    return item_id in (owed(task) if owed_ids is None else owed_ids)


def item_object(task: Task, item_id: str, fields: dict, body: str,
                subtasks: list[tuple[str, dict, str]] | None = None, asked: dict | None = None,
                owed_ids: set[str] | None = None) -> dict:
    """An inbox item; `asked` is asks.by_item() of its task and `owed_ids` owed(task), read once for a list of
    items."""
    from . import asks
    subtasks = items(task, 's') if subtasks is None else subtasks
    asked = asks.visible(task) if asked is None else asked
    evidence = [str(e) for e in as_list(fields.get('evidence'))]
    review = None
    for path in evidence:
        match = re.fullmatch(r'(?:.*/)?reviews/(r\d+)\.md', path)
        if match and task.has(match[1]):
            found = review_object(task, match[1], store.read(task.path(match[1]))[0])
            review = {key: found[key] for key in ('id', 'verdict', 'findings', 'criteria')}
            break
    return {
        'id': item_id,
        'task': task.id,
        'workspace': task.place.name,
        'type': fields.get('type'),
        'gate': fields.get('gate') or None,
        'title': fields.get('title') or '',
        'from': fields.get('from') or None,
        'blocks': [str(b) for b in as_list(fields.get('blocks'))],
        'refs': [str(r) for r in as_list(fields.get('refs'))],
        'evidence': evidence,
        'status': fields.get('status') or 'open',
        'note': fields.get('note') or '',
        'created': fields.get('created'),
        'answered': fields.get('answered') or None,
        'supersedes': fields.get('supersedes') or None,
        'superseded_by': fields.get('superseded_by') or None,
        'with_lead': with_lead(task, item_id, owed_ids),
        'body': body.strip(),
        'path': str(task.path(item_id)),
        'blocked_count': blocked_count(fields, subtasks),
        'review': review,
        'diff': diff_of(task, fields.get('range')),
        'vetoed': [str(v) for v in as_list(fields.get('vetoed'))],
        'comments': comments_of(fields),
        'fork': fields.get('fork') or None,
        'commands': [str(c) for c in as_list(fields.get('commands'))],
        'asks': asked.get(item_id, []),
    }


def show(task: Task) -> dict:
    """Everything of a task, as `show --json` prints it."""
    from . import asks
    asked = asks.visible(task)
    known = Sessions(task.place)
    subtasks = items(task, 's')
    gates = gates_of(store.read(task.file)[0])
    contracts = []
    folder = task.folder / 'contracts'
    for path in sorted(folder.glob('*.md')) if folder.is_dir() else []:
        contracts.append({'name': path.name[:-len('.md')], 'path': str(path),
                          'frozen': gates['G2']['status'] == 'approved'})
    every_item = items(task, 'i')
    owed_ids = owed(task, every_item)
    by_age = sorted(every_item, key=lambda entry: (entry[1].get('created') or '', store.number(entry[0])))
    return {
        'version': VERSION,
        'task': task_object(task, full=True),
        'plan': {'path': str(task.folder / 'plan.md'), 'exists': (task.folder / 'plan.md').is_file()},
        'contracts': contracts,
        'subtasks': [subtask_object(task, i, f, b, known) for i, f, b in subtasks],
        'decisions': [decision_object(task, i, f, b) for i, f, b in items(task, 'd')],
        'inbox': [item_object(task, i, f, b, subtasks, asked, owed_ids) for i, f, b in by_age],
        'reviews': [review_object(task, i, f) for i, f, _ in items(task, 'r')],
        'waits': waits.of_tasks([task]),
    }


def listing(tasks: list[Task]) -> dict:
    found = [task_object(task) for task in tasks]
    waiting = {}
    for wait in waits.of_tasks(tasks):   # the roots resolved: a wait may name its workspace through a link
        key = (os.path.realpath(wait['workspace_root']), wait['task'])
        waiting[key] = waiting.get(key, 0) + 1
    for task in found:
        task['waiting'] = waiting.get((os.path.realpath(task['workspace_root']), task['id']), 0)
    found.sort(key=lambda t: (-t['inbox_open'], t['name'], t['id']))
    return {'version': VERSION, 'tasks': found}


def inbox_text(items_found: list[dict], waits_found: list[dict]) -> str:
    """`ws task inbox list` as text: the items, then the waits."""
    from . import approvals
    lines = [line for i in items_found for line in (item_line(i), *approvals.lines(i))] or ['no open items']
    if waits_found:
        lines.append('waiting in their session:')
        lines += [f'  {waits.line(w)}' for w in waits_found]
    return '\n'.join(lines)


def inbox_key(item: dict):
    gate = item['gate'] if item['type'] == 'gate' and item['gate'] in GATES else None
    return (0 if gate else 1, list(GATES).index(gate) if gate else 0, -item['blocked_count'], item['created'] or '',
            store.number(item['id']))


def open_items(tasks: list[Task]) -> list[dict]:
    """The open items of the tasks, sorted gates first (G0 to G3), then by blocked_count, largest first, then oldest
    first; after them, in the same order, the items answered `changes` the lead still owes (`with_lead`)."""
    from . import asks
    found = []
    for task in tasks:
        subtasks, asked, every_item = items(task, 's'), asks.visible(task), items(task, 'i')
        owed_ids = owed(task, every_item)
        found += [item_object(task, i, f, b, subtasks, asked, owed_ids) for i, f, b in every_item
                  if f.get('status') == 'open' or i in owed_ids]
    return sorted(found, key=lambda item: (item['with_lead'], *inbox_key(item)))


# ----- the text forms -------------------------------------------------------------------------------------------------

def gate_line(gates: dict) -> str:
    marks = {'approved': '+', 'open': '?', 'changes': '!', 'pending': '.'}
    return ' '.join(f'{g}{marks.get(v["status"], ".")}' for g, v in gates.items())


def task_line(task: dict) -> str:
    counts_text = '/'.join(str(task['subtasks'][s]) for s in ('active', 'proposed', 'done'))
    return (f"{task['id']}  {task['status']}  {gate_line(task['gates'])}  subtasks {counts_text} (active/proposed/"
            f"done)  inbox {task['inbox_open']}  {task['goal']}")


def item_line(item: dict, with_task: bool = True) -> str:
    kind = item['type'] + (f" {item['gate']}" if item['gate'] else '')
    where = f"{item['task']} " if with_task else ''
    return (f"{where}{item['id']}  {item['status']}  {kind}  blocks {item['blocked_count']}: {item['title']}"
            + (f"  (from {item['from']})" if item['from'] else '')
            + ('  (with the lead)' if item.get('with_lead') else '')
            + (f"  (superseded by {item['superseded_by']})" if item.get('superseded_by') else ''))


def show_text(shown: dict) -> str:
    from . import approvals
    task = shown['task']
    lines = [f"{task['id']}  {task['status']}  {gate_line(task['gates'])}", f"  goal: {task['goal']}",
             f"  lead: {task['lead'] or 'none'}", f"  folder: {task['path']}"]
    for criterion in task['acceptance']:
        lines.append(f"  {criterion['id']}: {criterion['text']}")
    lines.append('subtasks:' if shown['subtasks'] else 'no subtasks')
    for s in shown['subtasks']:
        session = f", {s['session']['state']}" if s['session'] else ''
        parent = f" (from {s['parent']})" if s['parent'] else ''
        prs = ''.join(f"; PR {pr['ref']} {pr['state']}" for pr in s['prs'])
        lines.append(f"  {s['id']}  {s['status']}  {s['title']}{parent}; fork: {s['fork'] or 'none'}{session}{prs}")
    if task['prs_open']:
        lines.append('PRs still open:')
        lines += [f"  {pr['subtask']}  {pr['ref']}" for pr in task['prs_open']]
    elif task['status'] == 'merging':
        lines.append(f"no PR is open any more: ws task prs {task['id']} marks the task done")
    if shown['decisions']:
        lines.append('decisions:')
        lines += [f"  {d['id']}  {d['status']}  {d['title']}" for d in shown['decisions']]
    lines.append('inbox:' if shown['inbox'] else 'inbox empty')
    for item in shown['inbox']:
        lines += [f'  {item_line(item, with_task=False)}', *approvals.lines(item)]
    if shown.get('waits'):
        lines.append('waiting:')
        lines += [f'  {waits.line(w, with_task=False)}' for w in shown['waits']]
    if shown['reviews']:
        lines.append('reviews:')
        lines += [f"  {r['id']}  {r['verdict'] or '?'}  item {r['item'] or '-'}" for r in shown['reviews']]
    return '\n'.join(lines)
