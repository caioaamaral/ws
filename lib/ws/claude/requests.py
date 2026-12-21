"""Requests between sessions: work asked of a session that exists but is not running, waiting until it is resumed.

One markdown file each, <workspace>/.ws/agents/requests/<stem>/<id>.md, the fields in its frontmatter (who it is
for, who asked, a time for each state) and the text as its body. Only ws writes them; a state change holds the
request's lock (`.<id>.lock` next to it) while it checks the state, so two takers never both win. A new session asked
from inside a session is a handoff instead (ws.claude.handoffs). Not to be confused with the refresh requests of
entrypoints (`refresh --request`), kept in the registry.
"""
from __future__ import annotations

import json
import os
import time
import uuid
from pathlib import Path
from typing import Callable

from . import bounds, sessions
from ..lib import frontmatter
from ..lib.files import FileLock, atomic_write, lock_path
from .briefs import lead_of
from .place import ClaudeError, Place, stem
from .registry import is_done, load
from .text import first_line, now_iso, utc_seconds

STATES = ('pending', 'taken', 'done', 'declined')
CLAUDE_CLEANUP_DAYS = 30
FIELDS = ('for', 'from', 'asked', 'state', 'now', 'title', 'taken', 'taken_by', 'done', 'declined', 'reason')

LEFT = 'Requests other sessions left for you while you were not running. '
PROPOSE = 'For each one, tell the user what it asks and propose how you would do it; start only once the user agrees. '
CLOSE = ('Close each one you were given: `ws claude request --done <id>` once its work is done, '
         '`ws claude request --decline <id> --reason "<why>"` if it will not be done.')
NOTICE = LEFT + PROPOSE + CLOSE

DONE_NOTICE = (
    'Your goal is done. Decide with the user whether a request belongs to it: take it by giving yourself a new goal '
    '(`ws claude scope --goal "<one line>"`); otherwise decline it with the reason given below, which tells the asker '
    'to ask a new fork.')


def handling(place: Place, fork: dict | None) -> str:
    """What a session does with the requests it is given: propose in the chat and wait for the user's yes; a fork on
    a task never asks there (ADR 0003, D5), so its lead uses the task's inbox and a worker asks the lead."""
    if not fork or not fork.get('task'):
        return PROPOSE
    task, subtask = fork['task'], fork.get('subtask') or ''
    if subtask:
        lead = lead_of(place, task) or '<lead>'
        return (f'You work on {subtask} of the task {task}: do what a request asks when it falls within your subtask, '
                'without asking in this session. Anything else, and anything that needs the user\'s yes, goes to your '
                f'lead first (`ws claude request {lead} "<question>"`, or SendMessage to `{lead}`), who answers it or '
                'puts it in the inbox; start it once the lead answers. ')
    return (f'You lead the task {task}: do what a request asks when it falls within the task and is yours to decide, '
            "without asking in this session. What needs the user's yes goes in the task's inbox "
            f'(`ws task inbox add {task} --type <gate|contract|decision-batch|criterion|approval> --title "<t>" --text "<what '
            'it asks>"`); start it once the user approves the item. ')


def done_handling(place: Place, fork: dict | None) -> str:
    """DONE_NOTICE, for a fork on a task decided without the user in the chat."""
    if not fork or not fork.get('task'):
        return DONE_NOTICE
    who = f'with your lead (`{lead_of(place, fork["task"]) or "<lead>"}`)' if fork.get('subtask') else 'yourself'
    return DONE_NOTICE.replace('with the user', who)


def as_object(place: Place, path: Path) -> dict | None:
    """A request file as tools see it (`request --list --json`, `list --json`); None when it does not read."""
    try:
        fields, body = frontmatter.read(Path(path).read_text())
    except OSError:
        return None
    if not fields.get('for') or fields.get('state') not in STATES:
        return None
    out = {'id': Path(path).stem}
    for key in FIELDS:
        out[key] = fields.get(key)
    out['now'] = bool(out['now'])
    out['text'] = body.strip()
    try:
        out['path'] = str(Path(path).relative_to(place.root))
    except ValueError:
        out['path'] = str(path)
    return out


def files(place: Place) -> list[Path]:
    """The request files of a workspace, oldest first (ids sort by time); dot files are locks or being written."""
    return sorted((p for p in place.requests_dir.glob('*/*.md') if not p.name.startswith('.')), key=lambda p: p.name)


def read_all(place: Place) -> list[dict]:
    return [r for r in (as_object(place, p) for p in files(place)) if r]


def open_ones(place: Place) -> list[dict]:
    return [r for r in read_all(place) if r['state'] in ('pending', 'taken')]


def claude_cleanup_days(place: Place) -> int:
    """Claude Code's `cleanupPeriodDays`, read in its order: the workspace's settings.local.json, its settings.json,
    then the user's settings; 30, Claude Code's default, when none sets it."""
    folder = place.root / '.claude'
    for path in (folder / 'settings.local.json', folder / 'settings.json', place.claude_home / 'settings.json'):
        try:
            days = json.loads(path.read_text()).get('cleanupPeriodDays')
        except (OSError, json.JSONDecodeError, AttributeError):
            continue
        if isinstance(days, int) and not isinstance(days, bool) and days >= 0:
            return days
    return CLAUDE_CLEANUP_DAYS


def closed_kept_days(place: Place) -> int:
    """How long closed requests are kept: as long as Claude Code keeps the transcripts, so a request lives as long as
    the sessions it names; less when the workspace's .ws/config sets `claude.requests-kept-days`, never more."""
    days = claude_cleanup_days(place)
    try:
        override = int(place.conf.get('claude.requests-kept-days', ''))
    except ValueError:
        return days
    return min(override, days) if override >= 0 else days


def new_id() -> str:
    """A sortable, time-based id: 20261013T101500Z-a1b2."""
    return time.strftime('%Y%m%dT%H%M%SZ', time.gmtime(time.time())) + '-' + uuid.uuid4().hex[:4]


def prune(place: Place, dry: bool = False) -> int:
    """Deletes the requests done or declined more than `closed_kept_days()` ago (by the time they were closed);
    open ones stay until closed. Returns how many it deleted, or would delete when dry."""
    limit = time.time() - closed_kept_days(place) * 86400
    count = 0
    for path in files(place):
        request = as_object(place, path)
        if not request or request['state'] not in ('done', 'declined'):
            continue
        closed = utc_seconds(request.get(request['state']))
        if closed is None:
            closed = path.stat().st_mtime
        if closed < limit:
            count += 1
            if not dry:
                path.unlink(missing_ok=True)
                lock_path(path).unlink(missing_ok=True)
    return count


def find(place: Place, request_id: str) -> Path:
    found = list(place.requests_dir.glob(f'*/{request_id}.md'))
    if not found:
        raise ClaudeError(f'ws claude: no request {request_id} in {place.short_rel(place.requests_dir)}')
    return found[0]


def change_file(place: Place, path: Path, change, order=FIELDS) -> dict:
    """Under the file's lock: reads its frontmatter, lets `change(fields)` edit it (an error text refuses and leaves
    the file as it was), and writes it back through a temporary file."""
    with FileLock(path):
        try:
            fields, body = frontmatter.read(Path(path).read_text())
        except FileNotFoundError:
            raise ClaudeError(f'ws claude: {place.short_rel(path)} is gone')
        error = change(fields)
        if error:
            raise ClaudeError(f'ws claude: {error}')
        atomic_write(path, frontmatter.write(fields, body, order))
    return fields


def caller(place: Place, registry: dict) -> dict | None:
    """{id, name} of the session running this command ($CLAUDE_CODE_SESSION_ID), or None outside a session."""
    session_id = place.env('CLAUDE_CODE_SESSION_ID')
    if not session_id:
        return None
    name = (sessions.live_name(sessions.running(place).get(session_id) or {})
            or bounds.of(place, session_id, registry)[0])
    return {'id': session_id, 'name': name}


def done_reason(fork: dict) -> str:
    """The reason a fork whose goal is done gives when it declines a request: ask a new fork, through a handoff."""
    entrypoint = fork.get('entrypoint') or '<entrypoint>'
    return (f"goal done ({fork.get('done') or 'no date'}); ask a new fork instead, through a handoff: "
            f"ws claude fork {entrypoint} <topic> --prompt '<text>' (run from a session, it writes the handoff)")


def target(place: Place, key: str, registry: dict) -> dict:
    """{id, name} of the session a request is for: a fork's name in the registry, else a session's name, id or id
    prefix. Entrypoints are refused: they are never worked in."""
    if key in registry['entrypoints']:
        raise ClaudeError(f'ws claude: {key} is an entrypoint, never worked in; fork it with the request as its '
                          f'prompt: ws claude fork {key} <topic> --prompt "<text>"')
    for session_id, fork in registry['forks'].items():
        if fork.get('name') == key:
            return {'id': session_id, 'name': key}
    session = sessions.find(place, key)
    if session.id in {e['id'] for e in registry['entrypoints'].values()}:
        raise ClaudeError(f'ws claude: {key} is an entrypoint, never worked in')
    name = registry['forks'].get(session.id, {}).get('name') or session.name
    if not name:
        raise ClaudeError(f'ws claude: {key} has no name, and a request is filed under its session\'s name; '
                          'name it first')
    return {'id': session.id, 'name': name}


def describe(request: dict) -> str:
    """One line: id, state, for whom, who asks, the title."""
    now = ', now' if request.get('now') else ''
    return (f"{request['id']}  {request['state']}{now}  for {request['for']}, from {request.get('from') or 'the user'}: "
            f"{request.get('title') or ''}")


def ask(place: Place, key: str, text: str | Callable[[], str], now: bool, queue: bool = False) -> str:
    """Writes a request for a session; returns the line that says when it will take it. A text given as a function
    (reading stdin) is read once the session is known to take requests. A session running without the ws inbox
    would not see the request until its next start: refused, unless `queue` says to leave it for then (`ws task`
    answering a lead that runs without one: the answer is recorded in the task either way)."""
    from .inbox import has_channel
    registry = load(place.registry_file)
    found = target(place, key, registry)
    live = sessions.running(place).get(found['id'])
    unreachable = bool(live) and not has_channel(place, live)
    if unreachable and not queue:
        raise ClaudeError(f"ws claude: {found['name']} is running without the ws inbox (started before it, by hand, "
                          'or with claude.channel off): send it a message (SendMessage) instead, or ask again once it '
                          'stopped (or leave it for its next start with --queue)')
    if callable(text):
        text = text()
    if not text.strip():
        raise ClaudeError('ws claude: the request has no text')
    asker = caller(place, registry)
    fields = {'for': found['name'], 'from': asker['name'] if asker else None, 'asked': now_iso(),
              'state': 'pending', 'now': bool(now), 'title': first_line(text, 80)}
    request_id = new_id()
    prune(place)
    atomic_write(place.requests_dir / stem(found['name']) / f'{request_id}.md',
                 frontmatter.write(fields, text.strip() + '\n', FIELDS))
    when = ('it is running without the ws inbox: it takes the request at its next start' if unreachable else
            'it is running: its inbox hands it the request now' if live else
            'a ws window resumes it now, or it takes the request at its next start' if now else
            'it takes the request when it is next resumed')
    return f"request {request_id} for {found['name']}: {when}"


def close(place: Place, request_id: str, action: str, reason: str | None = None, by: str | None = None) -> str:
    """Moves a request to another state: `take` (from pending), `back` (taken to pending), `done` or `decline`."""
    path = find(place, request_id)
    now = now_iso()
    if action == 'take':
        def change(fields):
            if fields.get('state') != 'pending':
                return f"the request {request_id} is {fields.get('state')}, not pending"
            fields.update(state='taken', taken=now,
                          taken_by=by or place.env('CLAUDE_CODE_SESSION_ID') or f'pid {os.getppid()}')
    elif action == 'back':
        def change(fields):
            if fields.get('state') != 'taken':
                return f"the request {request_id} is {fields.get('state')}, not taken"
            fields.pop('taken', None)
            fields.pop('taken_by', None)
            fields['state'] = 'pending'
            if reason:
                fields['reason'] = reason
    else:
        state = 'done' if action == 'done' else 'declined'

        def change(fields):
            if fields.get('state') in ('done', 'declined'):
                return f"the request {request_id} is already {fields.get('state')}"
            fields['state'] = state
            fields[state] = now
            if reason:
                fields['reason'] = reason
    fields = change_file(place, path, change)
    return f"request {request_id}: {fields['state']}"


def listing(place: Place, as_json: bool) -> str:
    found = open_ones(place)
    if as_json:
        return json.dumps(found, indent=2, ensure_ascii=False)
    lines = [describe(request) for request in found]
    if not found:
        lines.append('no open requests; ask a session with: ws claude request <session> "<text>"')
    return '\n'.join(lines)


def take(place: Place, path: Path, session_id: str) -> bool:
    """Marks a pending request taken by the session, under its lock; True only when this call moved it from pending to
    taken, so of a start hook and an inbox (or two inboxes) looking at once, one hands it over."""
    def change(fields):
        if fields.get('state') != 'pending':
            return f"{fields.get('state')} meanwhile"
        fields.update(state='taken', taken=now_iso(), taken_by=session_id)
    try:
        change_file(place, path, change)
    except ClaudeError:
        return False
    return True


def put_back(place: Place, path: Path, session_id: str) -> None:
    """Puts a request the session took back to pending (a push that did not go out); a no-op once it moved on."""
    def change(fields):
        if fields.get('state') != 'taken' or fields.get('taken_by') != session_id:
            return 'moved on'
        fields.pop('taken', None)
        fields.pop('taken_by', None)
        fields['state'] = 'pending'
    try:
        change_file(place, path, change)
    except ClaudeError:
        pass


def line(request: dict, decline: str = '<why>') -> str:
    """A request as a session reads it: who asked, the text, and how to close it."""
    return (f"Request {request['id']} from `{request.get('from') or 'the user'}` (asked {request['asked']}): "
            f"{request['text']}\n  When done: `ws claude request --done {request['id']}`; if not: "
            f"`ws claude request --decline {request['id']} --reason \"{decline}\"`.")


def name_of(place: Place, session_id: str, registry: dict | None = None) -> str | None:
    """The name a session's requests are filed under: its fork's, else its live name."""
    registry = registry if registry is not None else load(place.registry_file)
    return ((registry['forks'].get(session_id) or {}).get('name')
            or sessions.live_name(sessions.running(place).get(session_id) or {}))


def for_start(place: Place, session_id: str) -> str | None:
    """SessionStart: the text that hands a session the requests left for it (the folder of its name), the pending
    ones marked taken; one its inbox took first is the inbox's. Taken ones are shown again: a session resumed before
    it closed one is reminded of it, but not of one taken since its process started (the inbox pushed it in this
    run). None when there is none."""
    registry = load(place.registry_file)
    name = name_of(place, session_id, registry)
    if not name:
        return None
    folder = place.requests_dir / stem(name)
    fork = registry['forks'].get(session_id)
    lines = [LEFT + handling(place, fork) + CLOSE]
    decline = '<why>'
    if is_done(fork):
        decline = done_reason(fork)
        lines.append(done_handling(place, fork))
    notices = len(lines)
    started = sessions.process_started_at((sessions.running(place).get(session_id) or {}).get('pid'))
    for path in sorted(p for p in folder.glob('*.md') if not p.name.startswith('.')):
        request = as_object(place, path)
        if not request or request['state'] not in ('pending', 'taken'):
            continue
        if request['state'] == 'pending' and not take(place, path, session_id):
            continue
        taken = utc_seconds(request.get('taken'))
        if request['state'] == 'taken' and started and taken is not None and taken >= int(started):
            continue
        lines.append(f'- {line(request, decline)}')
    return None if len(lines) == notices else '\n'.join(lines)


def move(place: Place, old: str, new: str) -> bool:
    """Moves a renamed session's requests to its new name's folder and rewrites their `for`; True when it did."""
    source = place.requests_dir / stem(old)
    destination = place.requests_dir / stem(new)
    if not source.is_dir():
        return False
    destination.mkdir(parents=True, exist_ok=True)
    for path in sorted(source.glob('*.md')):
        if path.name.startswith('.'):
            continue
        with FileLock(path):
            fields, body = frontmatter.read(path.read_text())
            fields['for'] = new
            atomic_write(destination / path.name, frontmatter.write(fields, body, FIELDS))
            path.unlink()
    for leftover in source.glob('.*'):
        leftover.unlink(missing_ok=True)
    try:
        source.rmdir()
    except OSError:
        pass
    return True
