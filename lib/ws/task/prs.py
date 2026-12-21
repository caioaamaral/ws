"""The pull requests of a task: each subtask records its own (`ws task subtask pr`) in its front matter's `prs`, with
the state `gh` last gave. A subtask is done, and a task leaves `merging` for `done`, only once none of them is open.

A merged PR stays merged, so it is never read again; the others are read by the commands that decide on them
(`subtask done`, `subtask pr`, `prs`, the approval of G3), outside the task's lock. One `gh` cannot read keeps its
recorded state, `open` at first, so it holds the task back. One closed without a merge does not: it was dropped or
replaced.
"""
from __future__ import annotations

import re
import subprocess
from concurrent.futures import ThreadPoolExecutor

from . import TaskError, actions, store, views
from .store import Task
from ..claude.place import ClaudeError, Place
from ..claude.text import now_iso

REF = re.compile(r'(?:(?P<owner>[\w.-]+)/)?(?P<name>[\w.-]+)#(?P<number>[1-9]\d*)')
URL = re.compile(r'https://github\.com/(?P<owner>[\w.-]+)/(?P<name>[\w.-]+)/pull/(?P<number>[1-9]\d*)/?')
TIMEOUT = 20


def full_ref(place: Place, text: str) -> str:
    """`<owner>/<name>#<n>` of a PR given so, as its URL, or as `<package>#<n>`, whose clone's origin has the owner."""
    match = REF.fullmatch(text.strip()) or URL.fullmatch(text.strip())
    if not match:
        raise TaskError(f'ws task subtask pr: {text!r} is not <owner>/<name>#<n>, <package>#<n> or a PR\'s URL')
    repo = f"{match['owner']}/{match['name']}"
    if not match['owner']:
        from ..commands.housekeeping import origin_repo
        repo = origin_repo(place.root, match['name'])
        if not re.fullmatch(r'[\w.-]+/[\w.-]+', repo):
            raise TaskError(f"ws task subtask pr: no origin on GitHub in src/{match['name']}: give <owner>/<name>#"
                            f"{match['number']}")
    return f"{repo}#{match['number']}"


def read_state(place: Place, ref: str) -> str:
    """`open`, `merged` or `closed`, by `gh`; a TaskError with the reason when it does not say."""
    repo, _, number = ref.partition('#')
    try:
        done = subprocess.run(['gh', 'pr', 'view', number, '--repo', repo, '--json', 'state', '-q', '.state'],
                              env=place.context.environ, capture_output=True, text=True, timeout=TIMEOUT)
    except FileNotFoundError:
        raise TaskError('gh is not installed (sudo apt install gh, then: gh auth login)')
    except (OSError, subprocess.TimeoutExpired) as error:
        raise TaskError(f'gh failed: {error}')
    state = done.stdout.strip().lower()
    if done.returncode or state not in store.PR_STATES:
        raise TaskError(done.stderr.strip() or f'gh gave the state {state!r}')
    return state


def read_states(place: Place, refs: list[str]) -> tuple[dict[str, str], list[str]]:
    """({ref: state}, a line for each ref `gh` did not read)."""
    def one(ref):
        try:
            return ref, read_state(place, ref), None
        except TaskError as error:
            return ref, None, f'ws task: the PR {ref} could not be read: {error}'
    refs = list(dict.fromkeys(refs))
    if not refs:
        return {}, []
    with ThreadPoolExecutor(max_workers=8) as pool:
        found = list(pool.map(one, refs))
    return {ref: state for ref, state, _ in found if state}, [error for *_, error in found if error]


def waiting(task: Task) -> list[dict]:
    """The PRs recorded open that hold the task back, {subtask, ref} each: a parked subtask's do not."""
    return views.open_prs(views.items(task, 's'))


def refresh(task: Task, only: str | None = None) -> tuple[list[str], list[str]]:
    """Reads the PRs not known merged, of every subtask or of `only`, and records the states that changed: (the
    subtasks one of whose PRs is now known merged, a line for each PR not read)."""
    subtasks = [(sid, fields) for sid, fields, _ in views.items(task, 's') if only in (None, sid)]
    states, errors = read_states(task.place, [pr['ref'] for _, fields in subtasks for pr in views.prs_of(fields)
                                              if pr['state'] != 'merged'])
    merged = []
    with store.locked(task.folder):
        for sid, _ in subtasks:
            fields, body = store.read(task.path(sid))
            before = views.prs_of(fields)
            after = [{**pr, 'state': states.get(pr['ref'], pr['state'])} for pr in before]
            if after != before:
                store.write(task.path(sid), {**fields, 'prs': after}, body, store.SUBTASK_FIELDS)
                if any(new['state'] == 'merged' != old['state'] for old, new in zip(before, after)):
                    merged.append(sid)
    return merged, errors


def finish(task: Task) -> tuple[list[str], list[str]]:
    """Marks a `merging` task done once no PR holds it back, and tells its lead: (lines to print, warnings); nothing
    for any other task."""
    with store.locked(task.folder):
        fields, body = store.read(task.file)
        if fields.get('status') != 'merging' or waiting(task):
            return [], []
        fields.update(status='done', done=now_iso())
        store.write(task.file, fields, body, store.TASK_FIELDS)
    told, warnings = actions.notify_lead(task, fields.get('lead'), [
        f'Task {task.id}: no PR of its subtasks is open any more, so the task is done.'])
    return [f'task {task.id}: done'] + ([told] if told else []), warnings


def record(task: Task, sid: str, given: list[str]) -> actions.Result:
    """Records a subtask's PRs, in place of those it had; `['']` removes them. The owning fork's, the lead's or the
    user's."""
    place = task.place
    refs = list(dict.fromkeys(full_ref(place, text) for text in given if text.strip()))
    me = actions.caller(place)
    with store.locked(task.folder):
        task_fields = store.read(task.file)[0]
        if task_fields.get('status') in ('done', 'closed'):
            raise TaskError(f"ws task subtask pr: {task.id} is {task_fields['status']}")
        fields, body = actions.subtask_fields(task, sid)
        if fields.get('status') not in ('active', 'done'):
            raise TaskError(f"ws task subtask pr: {sid} is {fields.get('status')}")
        if me and me not in (fields.get('fork'), task_fields.get('lead')):
            raise TaskError(f"ws task subtask pr: {sid} belongs to {fields.get('fork') or 'no fork'}; only its fork or "
                            'the lead records its PR')
        known = {pr['ref']: pr['state'] for pr in views.prs_of(fields)}
        fields['prs'] = [{'ref': ref, 'state': known.get(ref, 'open')} for ref in refs]
        store.write(task.path(sid), fields, body, store.SUBTASK_FIELDS)
    errors = refresh(task, sid)[1]
    lines, warnings = finish(task)
    obj = views.subtask_object(task, sid, *store.read(task.path(sid)), None)
    said = ', '.join(f"{pr['ref']} ({pr['state']})" for pr in obj['prs']) or 'none'
    return actions.Result('\n'.join([f'subtask {sid} of {task.id}: PR {said}'] + lines), obj, errors + warnings)


def check(task: Task) -> actions.Result:
    """`ws task prs`: reads the PRs again, tells the fork of each active subtask whose last open PR was merged, and
    marks a `merging` task done once none is open."""
    merged, errors = refresh(task)
    lines, warnings = finish(task)
    warnings = errors + warnings
    for sid in merged:
        fields = store.read(task.path(sid))[0]
        fork = fields.get('fork')
        if fields.get('status') != 'active' or not fork or any(p['state'] == 'open' for p in views.prs_of(fields)):
            continue
        if fork == actions.caller(task.place):
            lines.append(f'{sid} is yours and its PR is merged: ws task subtask done {task.id} {sid}')
            continue
        from ..claude import requests
        try:
            lines.append(requests.ask(task.place, fork, f'Task {task.id}: the PR of your subtask {sid} is merged: mark '
                                      f'it done (ws task subtask done {task.id} {sid}).', False, queue=True))
        except ClaudeError as error:
            warnings.append(f'ws task prs: {fork} got no request: {error}')
    found = [{'subtask': sid, **pr} for sid, fields, _ in views.items(task, 's') for pr in views.prs_of(fields)]
    status = store.read(task.file)[0].get('status')
    text = [f"{pr['subtask']}  {pr['ref']}  {pr['state']}" for pr in found] or [f'{task.id} has no PR recorded']
    return actions.Result('\n'.join(text + lines), {'task': task.id, 'status': status, 'prs': found,
                                                   'prs_open': waiting(task)}, warnings)


def look(task: Task, shown: dict) -> list[str]:
    """Puts the states `gh` gives now into what `show` is about to print, and writes nothing: a line for each PR not
    read."""
    states, errors = read_states(task.place, [pr['ref'] for sub in shown['subtasks'] for pr in sub['prs']
                                              if pr['state'] != 'merged'])
    for sub in shown['subtasks']:
        for pr in sub['prs']:
            pr['state'] = states.get(pr['ref'], pr['state'])
    shown['task']['prs_open'] = views.open_prs([(sub['id'], sub, '') for sub in shown['subtasks']])
    return errors
