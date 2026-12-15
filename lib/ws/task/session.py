"""What `ws claude` needs of tasks: a fork started on a task (`fork --task`), its environment, its peers within the
task, and the context its SessionStart hook gives it.

A fork with a task has `task` (`<package>/<name>`) and `subtask` (`s<N>`, empty for the lead) in its sessions.json
entry; the subtask file names it in `fork`, task.md in `lead`.
"""
from __future__ import annotations

import os
import re
import shlex

from . import TaskError, actions, store, views
from .store import Task
from ..claude.place import ClaudeError, Place


class Prepared:
    """A fork's task as `fork --task` checked it: the task, the subtask id (None for the lead) and its fields."""

    def __init__(self, task: Task, subtask: str | None, fields: dict, lead: bool):
        self.task, self.subtask, self.fields, self.lead = task, subtask, fields, lead

    @property
    def goal(self) -> str:
        if self.lead:
            return f'lead of the task {self.task.id}: {store.read(self.task.file)[0].get("goal") or ""}'.strip()
        return f"{self.task.id} {self.subtask}: {self.fields.get('title') or ''}".strip()

    @property
    def topic(self) -> str:
        """The topic of a fork started with no topic: `<task-name>-lead` for the lead, `<task-name>-<id>-<title>` for a
        subtask's fork, the title cut at a word to at most 30 characters."""
        name = self.task.id.split('/')[-1]
        if self.lead:
            return f'{name}-lead'
        return '-'.join(part for part in (name, self.subtask, title_words(self.fields.get('title') or '')) if part)


def title_words(title: str, limit: int = 30) -> str:
    """A title as topic words: lower case, an apostrophe dropped (subtask's, subtasks), every other run of
    non-alphanumerics one dash, cut after the last whole word that fits in `limit` (the first word cut short when
    even it is longer)."""
    words = re.sub(r'[^a-z0-9]+', '-', re.sub(r"['\u2019]", '', title.lower())).strip('-')
    if len(words) <= limit:
        return words
    cut = words[:limit + 1].rfind('-')
    return words[:cut] if cut > 0 else words[:limit]


def is_done(registry: dict, place: Place):
    """A function telling whether the fork of a name no longer holds its place: marked done, gone, or never started
    (no transcript and not running: quit before its first message, it can neither work nor end itself)."""
    from ..claude.sessions import unstarted_forks
    unstarted = unstarted_forks(place, registry)

    def done(name: str) -> bool:
        forks = [f for sid, f in registry['forks'].items() if f.get('name') == name and sid not in unstarted]
        return not forks or all(f.get('status') == 'done' for f in forks)
    return done


def prepare(place: Place, task_key: str | None, subtask: str | None, lead: bool, registry: dict) -> Prepared | None:
    """Checks `fork --task <task> [--subtask s<N>] [--lead]` before anything is written; None without --task."""
    if not task_key:
        if subtask or lead:
            raise ClaudeError('ws claude: --subtask and --lead go with --task <task>')
        return None
    if bool(subtask) == bool(lead):
        raise ClaudeError('ws claude: --task needs --subtask s<N> (a fork that works on it) or --lead (its lead)')
    try:
        task = store.find(place, task_key)
        fields = store.read(task.file)[0]
        if fields.get('status') in ('done', 'closed'):
            raise ClaudeError(f"ws claude: the task {task.id} is {fields['status']}")
        done = is_done(registry, place)
        if lead:
            if fields.get('lead') and not done(fields['lead']):
                raise ClaudeError(f"ws claude: {task.id} has the lead {fields['lead']}; end it first (ws claude scope "
                                  '--done, from it) or fork without --lead')
            return Prepared(task, None, {}, True)
        sub = actions.subtask_fields(task, subtask)[0]
    except TaskError as error:
        raise ClaudeError(str(error).replace('ws task', 'ws claude', 1))
    if sub.get('status') != 'active':
        raise ClaudeError(f"ws claude: the subtask {subtask} of {task.id} is {sub.get('status')}; a fork takes only an "
                          f'active one (ws task subtask approve {task.id} {subtask}, or its inbox item)')
    if sub.get('fork') and not done(sub['fork']):
        raise ClaudeError(f"ws claude: {sub['fork']} works on {subtask}; end it first (ws claude scope --done, from "
                          'it) before another fork takes it over')
    return Prepared(task, subtask, sub, False)


def bounds(prepared: Prepared, place: Place, entry_paths: list[str], given: list[str] | None) -> list[str]:
    """A task fork's bounds: the subtask's paths (else the entrypoint's) and its own subtask file, for a worker; the
    entrypoint's (or the given) bounds and the task folder, for the lead. Paths given with --paths are added."""
    folder = place.short_rel(prepared.task.folder)
    if prepared.lead:
        found = list(given or entry_paths) + [f'{folder}/**']
    else:
        found = views.as_list(prepared.fields.get('paths')) or list(entry_paths)
        found = found + list(given or []) + [place.short_rel(prepared.task.path(prepared.subtask))]
    return list(dict.fromkeys(found))


def glob_match(pattern: str, path: str) -> bool:
    """True when a bound (a glob, ** across folders) holds the path."""
    regex = ''
    for part in re.split(r'(\*\*/|\*\*|\*|\?)', pattern):
        regex += {'**/': '(?:.*/)?', '**': '.*', '*': '[^/]*', '?': '[^/]'}.get(part, re.escape(part))
    return re.fullmatch(regex, path) is not None


def sample_files(task: Task) -> list[str]:
    """The files of a task's folder, relative to it: those on disk, and one sample of each part a task gets later
    (plan.md, a subtask, an item, a decision, a review, a contract), so a bound that holds one of them counts even
    while the task is new."""
    samples = ['plan.md', 'contracts/sample.md', 'contracts/sample.trailer.md']
    for prefix, folder in store.FOLDERS.items():
        samples += [f'{folder}/{prefix}1.md', f'{folder}/{prefix}1.trailer.md']
    found = [p.relative_to(task.folder).as_posix() for p in task.folder.rglob('*') if p.is_file()]
    return list(dict.fromkeys(found + samples))


def folder_bounds(place: Place, task: Task, paths: list[str],
                  files: list[str] | None = None) -> tuple[list[str], list[str]]:
    """(inside, wider): the bounds that lie in the task's folder, and the others that hold a file of it (`**`,
    `tasks/**`, `tasks/**/plan.md`); relative bounds or absolute ones alike. `files` (relative to the folder) are the
    files checked, by default those of `sample_files`."""
    from ..claude.bounds import glob_prefix, resolve
    files = sample_files(task) if files is None else files
    forms = {False: place.short_rel(task.folder), True: os.path.realpath(task.folder)}
    inside, wider = [], []
    for path in paths:
        folder = forms[path.startswith('/')]
        pattern = resolve(path)
        parts, prefix = folder.strip('/').split('/'), glob_prefix(pattern)
        if prefix[:len(parts)] == parts:
            inside.append(path)
        elif any(glob_match(pattern, f'{folder}/{file}') for file in files):
            wider.append(path)
    return inside, wider


def claim(place: Place, task: Task) -> list[str]:
    """`ws task new` run by a session: the task's folder joins its declared bounds, so a note on the task reaches it
    until a lead takes the task (`hand_over`). Returns the line to print; [] outside a session, for a session the
    registry does not know, or one whose bounds hold the folder already."""
    from ..claude import bounds, events
    from ..claude.registry import load, lock, save
    session_id = place.env('CLAUDE_CODE_SESSION_ID')
    if not session_id:
        return []
    with lock(place.registry_file):
        registry = load(place.registry_file)
        fork = registry['forks'].get(session_id)
        if fork is None:
            return []
        before = bounds.of(place, session_id, registry)[2]
        inside, wider = folder_bounds(place, task, before, [task.file.relative_to(task.folder).as_posix()])
        if inside or wider:
            return []
        added = f'{place.short_rel(task.folder)}/**'
        fork['paths'] = before + [added]
        save(registry, place.registry_file)
    events.write('scope', place.root, session=session_id, name=fork.get('name'), goal=fork.get('goal'),
                 paths=fork['paths'])
    return [f'added {added} to the bounds of {fork.get("name") or session_id[:8]}, until a lead takes the task']


def hand_over(place: Place, task: Task) -> list[str]:
    """`ws claude fork --task <t> --lead`: drops from every fork of the workspace that is not the task's own (its lead
    and its workers) each bound that lies in the task's folder, so notes on the task reach the lead alone. A wider
    bound stays (bounds have no exclusions), and so does a bound that is all the fork has left. Returns the lines to
    print: what was dropped from whom, and which running session still holds the folder."""
    from ..claude import events, sessions
    from ..claude.bounds import of
    from ..claude.registry import load, lock, save
    lines, changed = [], []
    folder, live = place.short_rel(task.folder), sessions.running(place)
    with lock(place.registry_file):
        registry = load(place.registry_file)
        for session_id, fork in registry['forks'].items():
            if fork.get('task') == task.id or fork.get('status') == 'done':
                continue
            name = fork.get('name') or session_id[:8]
            paths = of(place, session_id, registry)[2]
            inside, wider = folder_bounds(place, task, paths)
            kept = [p for p in paths if p not in inside]
            if inside and fork.get('paths') and kept:
                fork['paths'] = kept
                changed.append((session_id, fork))
                lines.append(f'dropped {", ".join(inside)} from the bounds of {name}: {folder} is the lead\'s now')
                inside = []
            if (inside or wider) and session_id in live:
                lines.append(f'{name} still holds {folder} ({", ".join(inside + wider)}); narrow it from that '
                             'session: ws claude scope --set-paths <the bounds it needs, without the folder>')
        if changed:
            save(registry, place.registry_file)
    for session_id, fork in changed:
        events.write('scope', place.root, session=session_id, name=fork.get('name'), goal=fork.get('goal'),
                     paths=fork['paths'])
    return lines


def record(prepared: Prepared, name: str, registry: dict) -> None:
    """After the fork is in the registry: the subtask names it in `fork`, or task.md in `lead`."""
    try:
        if prepared.lead:
            actions.set_lead(prepared.task, name, is_done(registry, prepared.task.place))
        else:
            actions.set_fork(prepared.task, prepared.subtask, name, is_done(registry, prepared.task.place))
    except TaskError as error:
        raise ClaudeError(str(error))


def environ(fork: dict | None) -> dict[str, str]:
    """WS_TASK and WS_SUBTASK of a fork with a task (WS_SUBTASK empty for the lead); {} for one without."""
    if not fork or not fork.get('task'):
        return {}
    return {'WS_TASK': fork['task'], 'WS_SUBTASK': fork.get('subtask') or ''}


def export(place: Place, fork: dict | None) -> None:
    """Writes WS_TASK and WS_SUBTASK into $CLAUDE_ENV_FILE for the session's shell commands, when it has a task; each
    line again only when its value changed."""
    env_file, values = place.env('CLAUDE_ENV_FILE'), environ(fork)
    if not env_file or not values:
        return
    try:
        with open(env_file, 'a+') as f:
            f.seek(0)
            text = f.read()
            lines = []
            for key, value in values.items():
                line = f'export {key}={shlex.quote(value)}'
                said = [entry for entry in text.splitlines() if entry.startswith(f'export {key}=')]
                if not said or said[-1] != line:
                    lines.append(line)
            if lines:
                f.write(('\n' if text and not text.endswith('\n') else '') + '\n'.join(lines) + '\n')
    except OSError:
        pass


def task_of(place: Place, fork: dict | None) -> Task | None:
    """The task of a fork's entry, or None (no task, or one gone)."""
    if not fork or not fork.get('task'):
        return None
    try:
        return store.find(place, fork['task'])
    except TaskError:
        return None


def peers(place: Place, session_id: str, registry: dict, live: dict) -> list[dict]:
    """The running forks of the same task as a session, with their subtask's id, title and status; [] without a
    task."""
    fork = registry['forks'].get(session_id)
    task = task_of(place, fork)
    if not task:
        return []
    found = []
    for peer_id, peer in registry['forks'].items():
        if peer_id == session_id or peer.get('task') != fork['task'] or peer_id not in live:
            continue
        if peer.get('status') == 'done':
            continue
        sid = peer.get('subtask') or ''
        sub = store.read(task.path(sid))[0] if sid and task.has(sid) else {}
        found.append({'id': peer_id, 'name': peer.get('name') or peer_id[:8], 'goal': peer.get('goal'),
                      'paths': peer.get('paths') or [], 'status': live[peer_id].get('status', 'live'),
                      'subtask': sid, 'title': sub.get('title') or ('the lead' if not sid else ''),
                      'subtask_status': sub.get('status') or ''})
    return sorted(found, key=lambda p: (p['subtask'] != '', store.number(p['subtask']), p['name']))


def describe_peers(found: list[dict]) -> list[str]:
    if not found:
        return []
    lines = ['Sessions running now on the same task (coordinate with them whatever your bounds; SendMessage to their '
             'name):']
    for peer in found:
        what = f"{peer['subtask']} ({peer['subtask_status']}): {peer['title']}" if peer['subtask'] else 'the lead'
        lines.append(f"- `{peer['name']}` ({peer['status']}); {what}")
    return lines


def concerns(item: dict, name: str | None, subtask: str | None) -> bool:
    """An open item concerns a fork when it names its subtask in blocks or refs, or the fork raised it."""
    ids = set(item['blocks']) | set(item['refs'])
    return bool((subtask and subtask in ids) or (name and item['from'] == name) or 'all' in item['blocks'])


def start_context(place: Place, session_id: str, registry: dict) -> str | None:
    """SessionStart, for a fork with a task: task.md, its subtask file, and the open inbox items that concern it,
    with the rules of task work; None for a session without a task."""
    fork = registry['forks'].get(session_id)
    task = task_of(place, fork)
    if not task:
        return None
    sid, name = fork.get('subtask') or '', fork.get('name')
    role = f'the subtask {sid}' if sid else 'its lead'
    lead = store.read(task.file)[0].get('lead') or 'the lead in `ws task show`'
    lines = [f'You work on the task `{task.id}` as {role} (WS_TASK={task.id}, WS_SUBTASK={sid}). Task work is '
             f'approved by the user at four gates, through the inbox: `ws task show {task.id}` shows it all.']
    if sid:
        lines.append(f'- You never ask the user: send the question to the lead (SendMessage to `{lead}`), who answers '
                     'it or puts it in the inbox. Not with AskUserQuestion, not with `ws claude brief ask`, not as a '
                     'question your reply ends on.')
    else:
        lines.append('- You ask the user only through the inbox: '
                     f'`ws task inbox add {task.id} --type <gate|contract|decision-batch|criterion|approval> '
                     '--title "<t>" '
                     '--blocks <id>... --refs <id>... --text "<what it asks>"`. A question outside a gate becomes a '
                     f'decision (`ws task decision add {task.id}`) that goes in one `decision-batch`. Not with '
                     'AskUserQuestion, not with `ws claude brief ask`, not as a question your reply ends on. A worker '
                     'never asks the user: it sends you its question, and you answer it or put it in the inbox.')
    lines += [f'- Work found outside {"your subtask" if sid else "the plan"}: `ws task subtask propose {task.id} '
             '--title "<t>" --why "<w>" [--paths <glob>...]`, which the lead or the user decides.']
    if sid:
        lines.append(f'- Keep the "Handoff notes" of your subtask file current; when its work is merged or handed back: '
                     f'`ws task subtask done {task.id} {sid}`. Once you post its PR, record it (`ws task subtask pr '
                     f'{task.id} {sid} <package>#<n>`): done is refused while that PR is open.')
    else:
        lines.append(f'- As the lead you write plan.md and decisions/ (`ws task decision add {task.id} --title "<t>"`), '
                     f'and open the gates (`ws task inbox add {task.id} --type gate --gate G<N> ...`); the user\'s '
                     'answers reach you as requests.')
    lines.append('- A risky command that needs the user\'s yes (a force-push, a history rewrite): '
                 + ('send your lead the exact command and why; the lead opens an `approval` item.' if sid else
                    f'`ws task inbox add {task.id} --type approval --for <s<N>|lead> --command \'<line>\' --title '
                    '"<t>" --text "<why, and what is lost>"`.')
                 + ' Run it only once the item is approved; the usual permission prompt still comes.')
    lines += ['', f'`{place.short_rel(task.file)}`:', '', store.split(task.file.read_text())[0].strip()]
    if sid and task.has(sid):
        lines += ['', f'`{place.short_rel(task.path(sid))}`:', '', store.split(task.path(sid).read_text())[0].strip()]
    subtasks = views.items(task, 's')
    # never an ask: the asks stay apart from the review (ADR 0003, D10)
    mine = [views.item_object(task, i, f, b, subtasks, asked={}) for i, f, b in views.items(task, 'i')
            if f.get('status') == 'open']
    mine = [item for item in mine if concerns(item, name, sid) or (not sid)]
    if mine:
        lines += ['', 'Open inbox items that concern you:' if sid else 'Open inbox items of the task:']
        lines += [f'- {views.item_line(item, with_task=False)}' for item in mine]
    owed = [] if sid else [views.item_object(task, i, f, b, subtasks, asked={}) for i, f, b in views.items(task, 'i')
                           if views.with_lead(f)]
    if owed:
        lines += ['', 'Items the user answered with changes, waiting for the item that supersedes each '
                  f'(ws task inbox add {task.id} ... --supersedes i<N>):']
        lines += [f'- {views.item_line(item, with_task=False)}' for item in owed]
    return '\n'.join(lines)
