"""Every write of `ws task`: each runs under the task folder's lock, checks the files as they are then, and writes
the files it changes whole. Each returns (the line to print, the object written, warnings for stderr).
"""
from __future__ import annotations

import json
import re

from . import TaskError, store, views
from .store import GATES, Task
from ..claude.place import ClaudeError, Place
from ..claude.text import now_iso

SUBTASK_BODY = '## Handoff notes\n\n<!-- The owning fork\'s: what is done, what is left, where to look. -->\n'


class Result:
    def __init__(self, line: str, obj: dict, warnings: list[str] | None = None):
        self.line, self.obj, self.warnings = line, obj, warnings or []


def caller(place: Place) -> str | None:
    """The name of the session running this command, or None for the user's own shell."""
    from ..claude.registry import load
    from ..claude.requests import caller as session_caller
    found = session_caller(place, load(place.registry_file))
    return (found or {}).get('name') or None


def caller_fork(place: Place) -> dict:
    """The registry entry of the session running this command, {} outside one."""
    from ..claude.registry import load
    session_id = place.env('CLAUDE_CODE_SESSION_ID')
    return load(place.registry_file)['forks'].get(session_id or '', {}) if session_id else {}


# ----- the task -------------------------------------------------------------------------------------------------------

def new(place: Place, name: str, package: str, goal: str, accept: list[str]) -> Result:
    store.check_name('the task name', name)
    store.check_name('the package', package)
    if not goal or not goal.strip() or '\n' in goal.strip():
        raise TaskError('ws task new: --goal is one line')
    folder = store.folder_of(place, package, name)
    if store.task_file(folder):
        raise TaskError(f'ws task new: the task {package}/{name} exists ({place.short(folder)})')
    clash = [t.id for t in store.every(place) if t.name == name]
    fields = {
        'kind': 'task', 'name': name, 'package': package, 'goal': goal.strip(), 'lead': None, 'status': 'spec',
        'acceptance': [{'id': f'a{n}', 'text': text.strip()} for n, text in enumerate(accept or [], 1)],
        'gates': {gate: {'name': label, 'status': 'pending', 'item': None, 'at': None} for gate, label in GATES.items()},
        'created': now_iso(),
    }
    body = (f'# {name}\n\n{goal.strip()}\n\n## Out of scope\n\n'
            '<!-- What this task does not do: the user\'s, before G0. -->\n')
    with store.locked(folder):
        try:
            if store.task_file(folder):
                raise FileExistsError
            store.create(folder / 'task.md')
        except FileExistsError:
            raise TaskError(f'ws task new: the task {package}/{name} was made meanwhile')
        store.write(folder / 'task.md', fields, body, store.TASK_FIELDS)
        store.track(place, folder / 'task.md')
    task = Task(place, package, name, folder)
    warnings = [f'ws task new: {", ".join(clash)} has the same name: give {task.id} in full'] if clash else []
    return Result(f'task {task.id}: {place.short(task.file)} (status spec; open G0 with: ws task inbox add {task.id} '
                  '--type gate --gate G0 --title "<what to approve>")', views.task_object(task), warnings)


def migrate(task: Task) -> Result:
    """Makes the plain files of a task made before ws task wrote trackable files (task.md, subtasks/s<N>.md,
    inbox/i<N>.md) trackable, each with `mdtrack init` under the task's lock, so notes can be kept on them."""
    if not store.has_mdtrack(task.place):
        raise TaskError('ws task migrate: mdtrack is not installed (https://github.com/caioaamaral/mdtrack)')
    made = []
    with store.locked(task.folder):
        plain = [task.file] + [task.path(i) for prefix in 'si' for i in task.ids(prefix)]
        for path in plain:
            if path.name.endswith(store.SUFFIX):
                continue
            made.append(store.track(task.place, path))
    line = (f'task {task.id}: {len(made)} files made trackable' if made
            else f'task {task.id}: every file is trackable already')
    return Result(line, {'task': task.id, 'tracked': [str(p) for p in made]}, [])


def change_task(task: Task, change) -> dict:
    """Under the task's lock: reads task.md, lets `change(fields)` edit it (an error text refuses), writes it back."""
    with store.locked(task.folder):
        fields, body = store.read(task.file)
        error = change(fields)
        if error:
            raise TaskError(error)
        store.write(task.file, fields, body, store.TASK_FIELDS)
    return fields


def close(task: Task, reason: str | None) -> Result:
    def change(fields):
        if fields.get('status') in ('done', 'closed'):
            return f"ws task close: {task.id} is already {fields['status']}"
        fields.update(status='closed', closed=now_iso())
        if reason:
            fields['reason'] = reason
    change_task(task, change)
    return Result(f'task {task.id}: closed', views.task_object(task))


def set_lead(task: Task, name: str, is_done) -> None:
    """Makes a session the task's lead, in task.md; refuses while another lead is set and not done
    (`is_done(name)`)."""
    def change(fields):
        lead = fields.get('lead')
        if lead and lead != name and not is_done(lead):
            return (f'ws claude: {task.id} has the lead {lead}; end it first (ws claude scope --done, from it) or '
                    'fork without --lead')
        fields['lead'] = name
    change_task(task, change)


# ----- acceptance criteria --------------------------------------------------------------------------------------------

def one_line(text: str | None, what: str) -> str:
    if not text or not text.strip() or '\n' in text.strip():
        raise TaskError(f'{what} is one line')
    return text.strip()


def change_criteria(task: Task, verb: str, cid: str | None, text: str | None, item: str | None) -> Result:
    """The user's change to task.md's acceptance criteria: `add` a new one (the next number, never one taken before),
    `set` the text of one, `drop` one (kept in task.md as dropped, so its id is never given again). Refused to a fork on
    the task, which proposes a change through the inbox (a `criterion` item). With `item`, that open criterion item is
    approved with it; else the lead is told."""
    from .asks import kept_out
    command = f'ws task criterion {verb}'
    why = kept_out(task)
    if why:
        raise TaskError(f"{command}: the acceptance criteria are the user's; {why} proposes a change through the inbox: "
                        f'ws task inbox add {task.id} --type criterion --title "<what changes>" [--refs a<N>] '
                        '--text "<the new text, and why>"')
    if verb != 'drop':
        text = one_line(text, f'{command}: the criterion')
    if verb != 'add' and not re.fullmatch(r'a\d+', cid or ''):
        raise TaskError(f'{command}: {cid!r} is not a criterion id (a<N>)')
    if item:
        found = item_fields(task, item, f'criterion {verb}')[0]
        if found.get('type') != 'criterion' or found.get('status') != 'open':
            raise TaskError(f"{command}: --item {item} is a {found.get('status')} {found.get('type')} item; it names an "
                            'open criterion item')
    now = now_iso()
    changed = {}

    def change(fields):
        if fields.get('status') in ('done', 'closed'):
            return f"{command}: {task.id} is {fields['status']}"
        criteria = views.criteria_of(fields)
        if verb == 'add':
            taken = [store.number(c['id']) for c in criteria]
            changed.update(id=f'a{max(taken, default=0) + 1}', text=text)
            criteria.append(dict(changed))
        else:
            entry = next((c for c in criteria if c['id'] == cid and not c.get('dropped')), None)
            if entry is None:
                return f'{command}: {task.id} has no criterion {cid} (ws task show {task.id})'
            if verb == 'set':
                entry['text'] = text
            else:
                entry['dropped'] = now
            changed.update(id=cid, text=entry['text'])
        fields['acceptance'] = criteria
    fields = change_task(task, change)
    said = {'add': 'added', 'set': 'now says', 'drop': 'dropped'}[verb]
    line = f"criterion {changed['id']} of {task.id}: {said}" + ('' if verb == 'drop' else f': {changed["text"]}')
    obj = {'task': task.id, 'action': verb, 'criterion': changed, 'acceptance': views.acceptance_of(fields)}
    if item:
        answered = answer(task, item, 'approve', f"applied: {changed['id']} {said}", [])
        return Result(f'{line}\n{answered.line}', obj, answered.warnings)
    told, warnings = notify_lead(task, fields.get('lead'), [
        f"Task {task.id}: {caller(task.place) or 'the user'} changed its acceptance criteria: {changed['id']} {said}"
        + ('.' if verb == 'drop' else f': "{changed["text"]}".')])
    return Result(line + (f'\n{told}' if told else ''), obj, warnings)


def notify_lead(task: Task, lead: str | None, lines: list[str]) -> tuple[str | None, list[str]]:
    """Leaves the task's lead a request with these lines (none without a lead, or when the lead runs the command)."""
    if not lead or lead == caller(task.place):
        return None, []
    from ..claude import requests
    lines = lines + [f'Read it with `ws -C {task.place.root} task show {task.id}`.']
    try:
        return requests.ask(task.place, lead, '\n'.join(lines), False, queue=True), []
    except ClaudeError as error:
        return None, [f'ws task: the change is recorded, but the lead {lead} got no request: {error}']


# ----- subtasks -------------------------------------------------------------------------------------------------------

def subtask_fields(task: Task, sid: str) -> tuple[dict, str]:
    if not re.fullmatch(r's\d+', sid or '') or not task.has(sid):
        raise TaskError(f'ws task: {task.id} has no subtask {sid} (ws task show {task.id})')
    return store.read(task.path(sid))


def check_test(test: str | None) -> str | None:
    if test is not None and (not test.strip() or '\n' in test.strip()):
        raise TaskError('ws task subtask: --test is one command line, run from the workspace root')
    return test.strip() if test else None


def propose(task: Task, title: str, why: str, parent: str | None, paths: list[str] | None,
            test: str | None = None) -> Result:
    """A new subtask, proposed, and the subtask-proposal item that decides it. The parent defaults to the subtask of
    the fork that proposes it, when it works on this task; its test command (run by the stop hook of its fork) to the
    parent's."""
    test = check_test(test)
    place = task.place
    if not title.strip() or not why.strip():
        raise TaskError('ws task subtask propose: --title and --why are one line each')
    me, mine = caller(place), caller_fork(place)
    if parent is None and mine.get('task') == task.id and mine.get('subtask'):
        parent = mine['subtask']
    with store.locked(task.folder):
        if parent:
            parent_fields = subtask_fields(task, parent)[0]
            if paths is None:
                paths = views.as_list(parent_fields.get('paths'))
            if test is None:
                test = parent_fields.get('test') or None
        sid, spath = store.new_file(task, 's')
        iid, ipath = store.new_file(task, 'i')
        now = now_iso()
        fields = {'kind': 'subtask', 'id': sid, 'title': title.strip(), 'parent': parent or None, 'fork': None,
                  'paths': list(paths or []), 'test': test, 'status': 'proposed', 'why': why.strip(), 'proposed_by': me,
                  'item': iid, 'created': now}
        store.write(spath, fields, f'# {sid}: {title.strip()}\n\n{SUBTASK_BODY}', store.SUBTASK_FIELDS)
        spath = store.track(place, spath)
        item = {'kind': 'inbox', 'id': iid, 'task': task.id, 'type': 'subtask-proposal', 'gate': None,
                'title': title.strip(), 'from': me, 'blocks': [parent] if parent else [], 'refs': [sid],
                'evidence': [], 'status': 'open', 'note': '', 'created': now, 'answered': None, 'supersedes': None}
        where = ', '.join(paths or []) or "the entrypoint's bounds"
        text = (f'A new subtask {sid}, "{title.strip()}"{f", under {parent}" if parent else ""}.\n\nWhy: {why.strip()}'
                f'\n\nBounds: {where}.\n')
        store.write(ipath, item, text, store.ITEM_FIELDS)
        store.track(place, ipath)
    obj = views.subtask_object(task, sid, *store.read(spath), None)
    return Result(f'subtask {sid} of {task.id}: proposed, decided by the inbox item {iid}', obj)


def answer_subtask(task: Task, sid: str, verdict: str, note: str | None, test: str | None = None) -> Result:
    """The lead's or the user's direct answer to a subtask: `approve` (proposed or parked to active) or `park`. An open
    subtask-proposal item about it alone is answered with it. `test` sets its test command."""
    test = check_test(test)
    target = {'approve': 'active', 'park': 'parked'}[verdict]
    allowed = {'approve': ('proposed', 'parked'), 'park': ('proposed', 'active')}[verdict]
    me, now = caller(task.place), now_iso()
    with store.locked(task.folder):
        fields, body = subtask_fields(task, sid)
        if fields.get('status') not in allowed:
            raise TaskError(f"ws task subtask {verdict}: {sid} is {fields.get('status')}")
        item_id = fields.get('item')
        fields.update(status=target, answered=now, item=None)
        if test:
            fields['test'] = test
        if note:
            fields['note'] = note
        store.write(task.path(sid), fields, body, store.SUBTASK_FIELDS)
        if item_id and task.has(item_id):
            item, text = store.read(task.path(item_id))
            if item.get('status') == 'open' and item.get('type') == 'subtask-proposal' and views.as_list(
                    item.get('refs')) == [sid]:
                item.update(status='approved' if verdict == 'approve' else 'parked', answered=now,
                            answered_by=me, note=note or f'answered directly (ws task subtask {verdict})')
                store.write(task.path(item_id), item, text, store.ITEM_FIELDS)
    obj = views.subtask_object(task, sid, *store.read(task.path(sid)), None)
    return Result(f'subtask {sid} of {task.id}: {target}', obj)


def subtask_done(task: Task, sid: str) -> Result:
    """The owning fork, or the lead, marks its subtask done; a session that is neither is refused, and so is a subtask
    with a PR still open, or one `gh` cannot read. The last one ends a `merging` task."""
    from . import prs
    place = task.place
    unread = prs.refresh(task, sid)[1]
    me = caller(place)
    lead = store.read(task.file)[0].get('lead')
    with store.locked(task.folder):
        fields, body = subtask_fields(task, sid)
        if fields.get('status') != 'active':
            raise TaskError(f"ws task subtask done: {sid} is {fields.get('status')}, not active")
        if me and me not in (fields.get('fork'), lead):
            raise TaskError(f"ws task subtask done: {sid} belongs to {fields.get('fork') or 'no fork'}; only its fork "
                            'or the lead marks it done')
        still = [pr['ref'] for pr in views.prs_of(fields) if pr['state'] == 'open']
        if still:
            raise TaskError(f"ws task subtask done: {sid} waits for its PR to be merged: {', '.join(still)}"
                            + ''.join(f'\n{line}' for line in unread))
        fields.update(status='done', done=now_iso())
        store.write(task.path(sid), fields, body, store.SUBTASK_FIELDS)
    lines, warnings = prs.finish(task)
    return Result('\n'.join([f'subtask {sid} of {task.id}: done'] + lines),
                  views.subtask_object(task, sid, fields, body, None), warnings)


def fork_named(task: Task, key: str, registry: dict) -> str:
    """The name of a fork of the registry given by its name, its session id or a prefix of it naming one fork."""
    forks = registry['forks']
    if any(f.get('name') == key for f in forks.values()):
        return key
    found = [i for i in forks if i == key] or [i for i in forks if key and i.startswith(key)]
    if len(found) == 1 and forks[found[0]].get('name'):
        return forks[found[0]]['name']
    if len(found) > 1:
        raise TaskError(f'ws task subtask assign: {key} names {len(found)} sessions; give more of its id, or its name')
    raise TaskError(f'ws task subtask assign: no fork {key} in {task.place.short(task.place.registry_file)} '
                    '(ws claude list)')


def set_test(task: Task, sid: str, test: str | None) -> Result:
    """The lead's or the user's: a subtask's test command, whatever its status (`approve --test` sets it only with the
    approval); an empty one removes it. Its fork's stop hook runs it from the workspace root, and `ws task review
    prepare` points it at the review worktree. Refused to a task's worker."""
    place = task.place
    mine = caller_fork(place)
    if place.env('WS_SUBTASK') or (mine.get('task') and mine.get('subtask')):
        raise TaskError('ws task subtask test: the lead or the user sets a test command; a worker asks the lead '
                        '(ws claude request <lead> "<what>")')
    test = check_test(test) if test and test.strip() else None
    with store.locked(task.folder):
        fields, body = subtask_fields(task, sid)
        if fields.get('status') == 'done':
            raise TaskError(f'ws task subtask test: {sid} is done')
        fields['test'] = test
        store.write(task.path(sid), fields, body, store.SUBTASK_FIELDS)
    obj = views.subtask_object(task, sid, *store.read(task.path(sid)), None)
    return Result(f"subtask {sid} of {task.id}: test {test or 'removed'}", obj)


def assign(task: Task, sid: str, key: str) -> Result:
    """The lead's or the user's: makes a fork (name or session id) the owner of a subtask, its `fork`, so that it
    writes the subtask's handoff notes and may mark it done; a fork may own several. Refused to a task's worker, and
    while another fork holds the subtask and is not done. The fork is told by a request."""
    from ..claude.registry import load
    from .session import is_done
    place = task.place
    mine = caller_fork(place)
    if place.env('WS_SUBTASK') or (mine.get('task') and mine.get('subtask')):
        raise TaskError('ws task subtask assign: the lead or the user gives a subtask to a fork; a worker asks the lead '
                        '(ws claude request <lead> "<what>")')
    registry = load(place.registry_file)
    name = fork_named(task, key, registry)
    with store.locked(task.folder):
        fields, body = subtask_fields(task, sid)
        if fields.get('status') == 'parked':
            raise TaskError(f'ws task subtask assign: {sid} is parked (ws task subtask approve {task.id} {sid} first)')
        holder = fields.get('fork')
        if holder == name:
            raise TaskError(f"ws task subtask assign: {sid} is {name}'s already")
        if holder and not is_done(registry, place)(holder):
            raise TaskError(f'ws task subtask assign: {holder} works on {sid}; end it first (ws claude scope --done, '
                            'from it) before it goes to another fork')
        fields['fork'] = name
        store.write(task.path(sid), fields, body, store.SUBTASK_FIELDS)
    line = f'subtask {sid} of {task.id}: assigned to {name}'
    warnings = []
    if name != caller(place):
        from ..claude import requests
        text = (f"Task {task.id}: the subtask {sid} (\"{fields.get('title')}\") is now yours: keep the \"Handoff notes\" "
                f'of {place.short_rel(task.path(sid))} current, and mark it done when its work is merged or handed back '
                f'(ws task subtask done {task.id} {sid}).')
        try:
            line += '\n' + requests.ask(place, name, text, False, queue=True)
        except ClaudeError as error:
            warnings.append(f'ws task subtask assign: {name} got no request: {error}')
    return Result(line, views.subtask_object(task, sid, fields, body, None), warnings)


def set_fork(task: Task, sid: str, name: str, is_done) -> None:
    """Records the fork that works on an active subtask; refuses while another fork has it and is not done."""
    with store.locked(task.folder):
        fields, body = subtask_fields(task, sid)
        if fields.get('status') != 'active':
            raise TaskError(f"ws claude: the subtask {sid} of {task.id} is {fields.get('status')}; a fork takes only an "
                            f'active one (ws task subtask approve {task.id} {sid}, or its inbox item)')
        if fields.get('fork') and fields['fork'] != name and not is_done(fields['fork']):
            raise TaskError(f"ws claude: {fields['fork']} works on {sid}; end it first (ws claude scope --done, from "
                            'it) before another fork takes it over')
        fields['fork'] = name
        store.write(task.path(sid), fields, body, store.SUBTASK_FIELDS)


# ----- decisions ------------------------------------------------------------------------------------------------------

def add_decision(task: Task, title: str, subtask: str | None) -> Result:
    if not title.strip():
        raise TaskError('ws task decision add: --title is one line')
    with store.locked(task.folder):
        if subtask:
            subtask_fields(task, subtask)
        did, path = store.new_file(task, 'd')
        fields = {'id': did, 'title': title.strip(), 'subtask': subtask or None, 'status': 'taken',
                  'by': caller(task.place), 'created': now_iso()}
        body = f'# {did}: {title.strip()}\n\n<!-- The decision and why: the lead\'s. -->\n'
        store.write(path, fields, body, store.DECISION_FIELDS)
    return Result(f'decision {did} of {task.id}: {place_rel(task, path)} (write the decision and why in it)',
                  views.decision_object(task, did, fields, body))


def place_rel(task: Task, path) -> str:
    return task.place.short_rel(path)


# ----- reviews --------------------------------------------------------------------------------------------------------

def criterion(text: str, known: list[str]) -> dict:
    """`a<N>=met|unmet|unknown` as {id, met}: met true, false or null."""
    cid, _, state = text.partition('=')
    values = {'met': True, 'unmet': False, 'unknown': None}
    if cid not in known or state not in values:
        raise TaskError(f'ws task review add: --criterion {text!r} is a<N>=met|unmet|unknown, a<N> one of '
                        f'{", ".join(known) or "(task.md has no criteria)"}')
    return {'id': cid, 'met': values[state]}


def finding(text: str) -> dict:
    """A JSON object {severity, file, issue, confirmed} as the review keeps it."""
    try:
        given = json.loads(text)
    except json.JSONDecodeError as error:
        raise TaskError(f'ws task review add: --finding is a JSON object ({error})')
    if (not isinstance(given, dict) or given.get('severity') not in store.SEVERITIES
            or not str(given.get('issue') or '').strip() or not isinstance(given.get('confirmed'), bool)):
        raise TaskError('ws task review add: --finding is {"severity": "high|medium|low", "file": "<path>", '
                        '"issue": "<what is wrong>", "confirmed": true|false}')
    return {'severity': given['severity'], 'file': str(given.get('file') or ''), 'issue': str(given['issue']).strip(),
            'confirmed': given['confirmed']}


def add_review(task: Task, subtask: str, diff_range: str, verdict: str, criteria: list[str], findings: list[str],
               item: str | None, text: str | None) -> Result:
    """The reviewer's report, reviews/r<N>.md: its front matter from the options (never written by hand), its text the
    reviewer's. With --item, the review is also added to that item's evidence."""
    if verdict not in store.VERDICTS:
        raise TaskError(f'ws task review add: --verdict is one of {", ".join(store.VERDICTS)}')
    if not re.fullmatch(r'(?:.+@)?[^@\s]+\.\.[^@\s]+', diff_range or ''):
        raise TaskError('ws task review add: --range is <base>..<head> or <repo path>@<base>..<head>')
    known = [a['id'] for a in views.acceptance_of(store.read(task.file)[0])]
    met = [criterion(c, known) for c in criteria]
    found = [finding(f) for f in findings]
    if verdict == 'pass' and any(f['confirmed'] and f['severity'] == 'high' for f in found):
        raise TaskError('ws task review add: a confirmed high finding cannot pass (--verdict changes or escalate)')
    with store.locked(task.folder):
        subtask_fields(task, subtask)
        if item and (not re.fullmatch(r'i\d+', item) or not task.has(item)):
            raise TaskError(f'ws task review add: --item {item}: {task.id} has no such item')
        rid, path = store.new_file(task, 'r')
        fields = {'kind': 'review', 'id': rid, 'item': item or None, 'subtask': subtask, 'range': diff_range,
                  'verdict': verdict, 'criteria': met, 'findings': found, 'by': caller(task.place),
                  'created': now_iso()}
        body = f'# {rid}: review of {subtask} ({diff_range})\n\n{(text or "").strip() or verdict}\n'
        store.write(path, fields, body, store.REVIEW_FIELDS)
        if item:
            entry, entry_text = store.read(task.path(item))
            evidence = [str(e) for e in views.as_list(entry.get('evidence'))]
            if f'reviews/{rid}.md' not in evidence:
                entry['evidence'] = evidence + [f'reviews/{rid}.md']
                store.write(task.path(item), entry, entry_text, store.ITEM_FIELDS)
    obj = views.review_object(task, rid, fields)
    where = f', evidence of {item}' if item else ''
    from . import worktrees
    return Result(f'review {rid} of {task.id}: {verdict} ({len(found)} findings{where})', obj,
                  worktrees.after_review(task, subtask, diff_range))


# ----- the inbox ------------------------------------------------------------------------------------------------------

def check_ref(task: Task, ref: str, what: str) -> None:
    if ref == 'all' or ref in GATES:
        return
    if re.fullmatch(r'a\d+', ref):
        if ref not in [c['id'] for c in views.acceptance_of(store.read(task.file)[0])]:
            raise TaskError(f'ws task inbox add: {what} {ref}: {task.id} has no criterion {ref}')
        return
    if re.fullmatch(r'[sd]\d+', ref):
        if not task.has(ref):
            raise TaskError(f'ws task inbox add: {what} {ref}: {task.id} has no {ref}')
        return
    contract = task.folder / 'contracts' / (ref if ref.endswith('.md') else f'{ref}.md')
    if not contract.is_file() and not (task.folder / ref).is_file():
        raise TaskError(f'ws task inbox add: {what} {ref} is not a subtask (s<N>), a decision (d<N>), a criterion '
                        '(a<N>), a gate, `all` or a file of contracts/')


def add_item(task: Task, kind: str, title: str, gate: str | None, blocks: list[str], refs: list[str],
             evidence: list[str], supersedes: str | None, text: str | None, diff_range: str | None,
             who: str | None = None, commands: list[str] | None = None) -> Result:
    if kind not in store.ITEM_TYPES:
        raise TaskError(f'ws task inbox add: --type is one of {", ".join(store.ITEM_TYPES)}')
    if (kind == 'gate') != bool(gate):
        raise TaskError('ws task inbox add: --gate G<N> goes with --type gate, and only with it')
    if gate and gate not in GATES:
        raise TaskError(f'ws task inbox add: --gate is one of {", ".join(GATES)}')
    if not title.strip():
        raise TaskError('ws task inbox add: --title is one line')
    if kind == 'decision-batch' and (not refs or not all(re.fullmatch(r'd\d+', r) for r in refs)):
        raise TaskError('ws task inbox add: a decision-batch lists its decisions in --refs (d<N>...)')
    if diff_range and not re.fullmatch(r'.+@[^@\s]+\.\.[^@\s]+', diff_range):
        raise TaskError('ws task inbox add: --range is <repo path>@<base>..<head>')
    approval = {}
    if kind == 'approval':
        from . import approvals
        approval = approvals.fields(task, who, commands or [])
        refs = refs if who == 'lead' or who in refs else [*refs, who]
    elif who or commands:
        raise TaskError('ws task inbox add: --for and --command go with --type approval')
    me = caller(task.place)
    now = now_iso()
    with store.locked(task.folder):
        for ref in blocks:
            check_ref(task, ref, '--blocks')
        for ref in refs:
            check_ref(task, ref, '--refs')
        if supersedes:
            if not re.fullmatch(r'i\d+', supersedes) or not task.has(supersedes):
                raise TaskError(f'ws task inbox add: --supersedes {supersedes}: {task.id} has no such item')
            old, old_text = store.read(task.path(supersedes))
            if old.get('status') != 'changes':
                raise TaskError(f"ws task inbox add: {supersedes} is {old.get('status')}; only an item answered with "
                                'changes is superseded')
            successor = old.get('superseded_by') or next(
                (i for i, f, _ in views.items(task, 'i') if f.get('supersedes') == supersedes), None)
            if successor:
                raise TaskError(f"ws task inbox add: {supersedes} is superseded by {successor} already")
            if old.get('type') != kind or (old.get('gate') or None) != gate:
                was = old.get('type') + (f" {old['gate']}" if old.get('gate') else '')
                raise TaskError(f'ws task inbox add: {supersedes} is a {was} item; the item that supersedes it is one '
                                'too')
        fields, body = store.read(task.file)
        gates = views.gates_of(fields)
        if gate:
            state = gates[gate]
            if state['status'] == 'approved':
                raise TaskError(f'ws task inbox add: {gate} is approved already')
            if state['status'] == 'open' and state['item'] and state['item'] != supersedes:
                raise TaskError(f"ws task inbox add: {gate} waits on {state['item']} already")
            if state['status'] == 'changes' and state['item'] and state['item'] != supersedes:
                raise TaskError(f"ws task inbox add: {gate} was answered with changes on {state['item']}: the new item "
                                f"supersedes it (--supersedes {state['item']})")
        iid, path = store.new_file(task, 'i')
        item = {'kind': 'inbox', 'id': iid, 'task': task.id, 'type': kind, 'gate': gate, 'title': title.strip(),
                'from': me, 'blocks': blocks, 'refs': refs, 'evidence': evidence, 'range': diff_range,
                'status': 'open', 'note': '', 'created': now, 'answered': None, 'supersedes': supersedes, **approval}
        if not diff_range:
            item.pop('range')
        store.write(path, item, (text or title).strip() + '\n', store.ITEM_FIELDS)
        path = store.track(task.place, path)
        if supersedes:
            old['superseded_by'] = iid
            store.write(task.path(supersedes), old, old_text, store.ITEM_FIELDS)
        if gate:
            gates[gate].update(status='open', item=iid, at=None)
            fields['gates'] = gates
            store.write(task.file, fields, body, store.TASK_FIELDS)
        for ref in refs:
            if re.fullmatch(r's\d+', ref):
                sub, sub_body = store.read(task.path(ref))
                if sub.get('status') == 'proposed':
                    sub['item'] = iid
                    store.write(task.path(ref), sub, sub_body, store.SUBTASK_FIELDS)
    obj = views.item_object(task, iid, *store.read(path))
    return Result(f'item {iid} of {task.id}: open ({kind}{" " + gate if gate else ""})'
                  + (f'; supersedes {supersedes}' if supersedes else ''), obj)


COMMENT = re.compile(r'(?P<file>[^=]+?):(?P<line>-?\d+)=(?P<text>.*)\Z', re.S)


def comment(text: str, verb: str) -> dict:
    """`<file>:<n>=<text>` (a line of the new file), `<file>:-<n>=<text>` (a removed line, its number in the old
    file) or `<file>=<text>` (the whole file) as {file, line, side, text, from_ask}."""
    match = COMMENT.match(text or '')
    if match:
        name, number, said = match['file'], int(match['line']), match['text']
    else:
        name, _, said = (text or '').partition('=')
        number = None
    name, said = name.strip(), said.strip()
    if not name or not said or '=' not in (text or '') or number == 0:
        raise TaskError(f'ws task inbox {verb}: --comment {text!r} is <file>:<n>=<text>, <file>:-<n>=<text> for a '
                        'removed line, or <file>=<text> for the whole file')
    return {'file': name, 'line': abs(number) if number is not None else None,
            'side': 'old' if number is not None and number < 0 else 'new', 'text': said, 'from_ask': None}


def comment_ref(entry: dict) -> str:
    """How a comment names its place: <file>:<n>, <file>:-<n>, or <file>."""
    if entry.get('line') is None:
        return str(entry.get('file'))
    return f"{entry['file']}:{'-' if entry.get('side') == 'old' else ''}{entry['line']}"


def comments_of(task: Task, iid: str, item: dict, given: list[str], from_asks: list[str], verb: str) -> list[dict]:
    """The review's comments of an answer: each --comment, a file of the item's diff when it has a range git reads;
    each --from-ask `<comment n>=a<N>` (n counted from 1) names an ask of this item the comment was turned from."""
    found = [comment(text, verb) for text in given]
    if found:
        from . import diff
        place = diff.parse_range(task, item.get('range'))
        try:
            files = diff.read(*place) if place else None
        except TaskError:
            files = None   # a diff git no longer reads: the comments stand as given
        if files is not None:
            names = {f['file'] for f in files} | {f['old_file'] for f in files if f['old_file']}
            stray = sorted({c['file'] for c in found} - names)
            if stray:
                raise TaskError(f'ws task inbox {verb}: {", ".join(stray)} not in the diff of {iid} '
                                f'(ws task inbox diff {task.id} {iid})')
    for text in from_asks:
        number, _, aid = (text or '').partition('=')
        if not number.isdigit() or not re.fullmatch(r'a\d+', aid):
            raise TaskError(f'ws task inbox {verb}: --from-ask {text!r} is <comment n>=a<N>, n counted from 1')
        if not 1 <= int(number) <= len(found):
            raise TaskError(f'ws task inbox {verb}: --from-ask {text}: there are {len(found)} --comment')
        if not (task.asks_folder(iid) / f'{aid}.md').is_file():
            raise TaskError(f'ws task inbox {verb}: --from-ask {text}: {iid} has no ask {aid}')
        found[int(number) - 1]['from_ask'] = aid
    return found


def item_fields(task: Task, iid: str, verb: str) -> tuple[dict, str]:
    if not re.fullmatch(r'i\d+', iid or '') or not task.has(iid):
        raise TaskError(f'ws task inbox {verb}: {task.id} has no item {iid}')
    return store.read(task.path(iid))


def answer(task: Task, iid: str, verdict: str, note: str | None, vetoes: list[str],
           comments: list[str] | None = None, from_asks: list[str] | None = None) -> Result:
    """The user's answer to an inbox item: approve, changes or park, with the review's comments on the lines of its
    diff. Approving a gate sets it approved (G0 makes the task active, G3 merging while a subtask's PR is open, else
    done); approving a subtask-proposal or a G1
    makes its proposed subtasks active, parking it parks them; a veto marks a decision of the batch vetoed. Then the
    task's lead gets a request saying so, with the comments."""
    if not re.fullmatch(r'i\d+', iid or '') or not task.has(iid):
        raise TaskError(f'ws task inbox {verdict}: {task.id} has no item {iid}')
    if from_asks and not comments:
        raise TaskError(f'ws task inbox {verdict}: --from-ask names a --comment')
    if verdict == 'changes' and not (note or '').strip() and not comments:
        raise TaskError('ws task inbox changes: --note or --comment says what to change')
    me, now = caller(task.place), now_iso()
    state = {'approve': 'approved', 'changes': 'changes', 'park': 'parked'}[verdict]
    from . import prs
    asked_for = store.read(task.path(iid))[0]
    ends = verdict == 'approve' and asked_for.get('gate') == 'G3' and asked_for.get('status') == 'open'
    unread = prs.refresh(task)[1] if ends else []   # gh is read before the lock is taken
    after_g3 = []
    with store.locked(task.folder):
        item, text = store.read(task.path(iid))
        if item.get('status') != 'open':
            raise TaskError(f"ws task inbox {verdict}: {iid} is {item.get('status')}; an item is answered once")
        if item.get('type') == 'approval' and verdict == 'approve':
            from . import approvals
            approvals.check_user(task, iid)
        said = comments_of(task, iid, item, comments or [], from_asks or [], verdict)
        refs = [str(r) for r in views.as_list(item.get('refs'))]
        if vetoes:
            if verdict != 'approve' or item.get('type') != 'decision-batch':
                raise TaskError('ws task inbox: --veto goes with approving a decision-batch')
            stray = [v for v in vetoes if v not in refs]
            if stray:
                raise TaskError(f'ws task inbox approve: {", ".join(stray)} not in the batch ({", ".join(refs)})')
        fields, body = store.read(task.file)
        gates = views.gates_of(fields)
        gate = item.get('gate') if item.get('type') == 'gate' else None
        changed_task = False
        if gate in gates and gates[gate]['item'] == iid:
            if verdict == 'approve':
                gates[gate].update(status='approved', at=now)
                if gate == 'G0' and fields.get('status') == 'spec':
                    fields['status'] = 'active'
                if gate == 'G3' and fields.get('status') in ('spec', 'active'):
                    still = [f"{pr['ref']} ({pr['subtask']})" for pr in prs.waiting(task)]
                    if still:
                        fields['status'] = 'merging'
                        after_g3 = [f"The task is merging: it is done once these PRs are merged: {', '.join(still)}."]
                    else:
                        fields.update(status='done', done=now)
                        after_g3 = ['The task is done.']
                    bare = [i for i, f, _ in views.items(task, 's') if f.get('status') == 'active'
                            and not views.prs_of(f)]
                    if bare:
                        after_g3.append(f"Still active, with no PR recorded (ws task subtask pr): {', '.join(bare)}.")
            elif verdict == 'changes':
                gates[gate].update(status='changes', at=now)
            else:
                gates[gate].update(status='pending', item=None, at=None)
            fields['gates'] = gates
            changed_task = True
        # The subtasks the answer decides: those it refers to, and for G1 without any, every one still proposed.
        deciding = [r for r in refs if re.fullmatch(r's\d+', r) and task.has(r)]
        if gate == 'G1' and not deciding:
            deciding = [i for i, f, _ in views.items(task, 's') if f.get('status') == 'proposed'
                        and f.get('item') in (None, '', iid)]
        moved = []
        for sid in deciding:
            sub, sub_body = store.read(task.path(sid))
            if sub.get('status') != 'proposed' or verdict == 'changes':
                continue
            sub.update(status='active' if verdict == 'approve' else 'parked', item=None, answered=now)
            store.write(task.path(sid), sub, sub_body, store.SUBTASK_FIELDS)
            moved.append(sid)
        settle(task, moved, 'approved' if verdict == 'approve' else 'parked', iid, me, now)
        for did in vetoes:
            decision, decision_body = store.read(task.path(did))
            decision.update(status='vetoed', vetoed=now)
            store.write(task.path(did), decision, decision_body, store.DECISION_FIELDS)
        item.update(status=state, note=(note or '').strip(), answered=now, answered_by=me)
        if vetoes:
            item['vetoed'] = vetoes
        if said:
            item['comments'] = said
        store.write(task.path(iid), item, text, store.ITEM_FIELDS)
        if changed_task:
            store.write(task.file, fields, body, store.TASK_FIELDS)
    line = f'item {iid} of {task.id}: {state}'
    if moved:
        line += f"; subtasks {', '.join(moved)} {'active' if verdict == 'approve' else 'parked'}"
    if vetoes:
        line += f"; vetoed {', '.join(vetoes)}"
    if said:
        line += f"; {len(said)} comment{'s' if len(said) > 1 else ''}"
    if gate and changed_task:
        line += f"; {gate} {gates[gate]['status']}"
    obj = views.item_object(task, iid, *store.read(task.path(iid)))
    line += ''.join(f'\n{each}' for each in after_g3)
    told, warnings = tell_lead(task, fields.get('lead'), me, iid, item, state, note, vetoes, moved, said, after_g3)
    if told:
        line += f'\n{told}'
    warnings = unread + warnings
    if item.get('type') == 'approval':
        from . import approvals
        told, more = approvals.tell_fork(task, iid, item, state, note, fields.get('lead'))
        line, warnings = line + (f'\n{told}' if told else ''), warnings + more
    return Result(line, obj, warnings)


def settle(task: Task, moved: list[str], state: str, by: str, me: str | None, now: str) -> None:
    """Answers the open subtask-proposal items left with nothing to decide: every subtask they refer to was just
    decided by another item (`by`), as a G1 decides the proposals it gathers. Runs under the task's lock."""
    if not moved:
        return
    for iid, item, text in views.items(task, 'i'):
        refs = [str(r) for r in views.as_list(item.get('refs'))]
        if (iid == by or item.get('status') != 'open' or item.get('type') != 'subtask-proposal' or not refs
                or not set(refs) <= set(moved)):
            continue
        item.update(status=state, answered=now, answered_by=me, note=f'decided by {by}')
        store.write(task.path(iid), item, text, store.ITEM_FIELDS)


def asked(task: Task, iid: str, aid: str) -> str:
    """The question of an ask, as a comment turned from it quotes it: never its answer."""
    try:
        return str(store.read(task.asks_folder(iid) / f'{aid}.md')[0].get('question') or '').strip()
    except TaskError:
        return ''


def comment_lines(task: Task, iid: str, said: list[dict]) -> list[str]:
    """The comments as the request lists them: `<file>:<n>: <text>`, one per line, a comment turned from an ask
    quoting the ask's question (the user's own words), never its answer, which stays in asks/."""
    lines = []
    for entry in said:
        line = f"{comment_ref(entry)}: {' '.join(str(entry['text']).split())}"
        question = asked(task, iid, entry['from_ask']) if entry.get('from_ask') else ''
        if question:
            line += f' (the user asked: "{" ".join(question.split())}")'
        lines.append(line)
    return lines


def tell_lead(task: Task, lead: str | None, me: str | None, iid: str, item: dict, state: str, note: str | None,
              vetoes: list[str], moved: list[str], said: list[dict] | None = None,
              after: list[str] | None = None) -> tuple[str | None, list[str]]:
    """Sends the task's lead a request with the answer, the review's comments and what follows (`after`), through
    `ws claude request`: its ws inbox when it runs with one, else a request file it takes at its next start. (what to print, warnings)."""
    if not lead:
        return None, [f'ws task: {task.id} has no lead, so no request was sent (fork one: ws claude fork <entrypoint> '
                      f'<topic> --task {task.id} --lead)']
    if lead == me:
        return None, []
    from ..claude import requests
    kind = item.get('type') + (f" {item['gate']}" if item.get('gate') else '')
    text = [f"Task {task.id}: {me or 'the user'} answered the inbox item {iid} ({kind}, \"{item.get('title')}\"): "
            f'{state}.']
    if note:
        text.append(f'Note: {note.strip()}')
    if moved:
        text.append(f"Subtasks now {'active' if state == 'approved' else 'parked'}: {', '.join(moved)}.")
    if vetoes:
        text.append(f"Vetoed: {', '.join(vetoes)}.")
    if item.get('type') == 'approval':
        from . import approvals
        text += (approvals.told(task, iid, item, state, None) if item.get('fork') == lead else
                 [f"{item.get('fork')} is told so by a request of its own."])
    if said:
        text.append('Comments on the diff:')
        text += comment_lines(task, iid, said)
    text += after or []
    text.append(f'Read it with `ws -C {task.place.root} task show {task.id}`.')
    try:
        return requests.ask(task.place, lead, '\n'.join(text), False, queue=True), []
    except ClaudeError as error:
        return None, [f'ws task: the answer is recorded, but the lead {lead} got no request: {error}']
