"""Entrypoints: sessions that are never worked in, only forked, each made by a setup conversation (`claude -p`).

A fork that changed what an entrypoint captured at setup (its setup prompt, the files its setup read, the summary it
replied with) records a refresh request on exit (`refresh --request`, from the ws:wrap-up skill). `refresh <name>`
answers them; until then `list` marks the entrypoint, `fork` offers to refresh it first, and a fork started from it
is told what is out of date (the SessionStart hook `refresh --hook`).
"""
from __future__ import annotations

import json
import logging
import subprocess
import uuid
from concurrent.futures import ThreadPoolExecutor

from . import events, sessions
from .names import entrypoint_name
from .place import ClaudeError, Place
from .registry import load, lock, save
from .text import bold, dim, local_now

log = logging.getLogger('ws.claude.entrypoints')

# Forks continue this conversation, so it must not tell them they are the entrypoint: a plain "you are the
# entrypoint, never worked in" made most forks refuse work, when measured.
FORKED_LATER = (
    'The entrypoint itself is never worked in: every task forks it, and a fork continues this conversation '
    'right after your reply. So any message that follows your reply comes from a fork: treat it as an ordinary '
    'task in a working session.')
WORKSPACE_SETUP = (
    'This conversation sets up `{name}`, the entrypoint session of the workspace `{workspace}`. ' + FORKED_LATER +
    ' Read .claude/README.md, then reply with one line: ready.')
PACKAGE_SETUP = (
    'This conversation sets up `{name}`, the entrypoint session for the package `{package}` of the workspace '
    '`{workspace}`. ' + FORKED_LATER + " Read src/{package}/README.md (this loads the package's rules), then reply "
    'with at most five lines: what the package is, its branch and open work.')


def setup_prompt(place: Place, name: str, scope: str) -> str:
    if scope == 'workspace':
        return WORKSPACE_SETUP.format(name=name, workspace=place.name)
    return PACKAGE_SETUP.format(name=name, package=scope, workspace=place.name)


def run_setup(place: Place, name: str, prompt: str, say, resume: str | None = None) -> str:
    """Runs a setup conversation; returns its session id. `say` prints a progress line."""
    session_id = str(uuid.uuid4())
    command = ['claude', '-p', '--session-id', session_id, '-n', name, '--output-format', 'json']
    if resume:
        command += ['--resume', resume, '--fork-session']
    command.append(prompt)
    say(dim(f'creating {name}...'))
    # WS_SETUP keeps the peers hook quiet: forks would inherit a list of peers frozen at setup time.
    result = subprocess.run(command, cwd=place.root, capture_output=True, text=True,
                            env=place.child_environ(WS_SETUP='1'))
    if result.returncode != 0:
        raise ClaudeError(f'ws claude: claude failed for {name}:\n{result.stderr or result.stdout}')
    reply = json.loads(result.stdout)
    say(f'{bold(name)}: ' + reply.get('result', '').strip())
    return reply.get('session_id', session_id)


def add(place: Place, package: str, name: str | None, session: str | None, say) -> str:
    registry = load(place.registry_file)
    name = name or entrypoint_name(place, package)
    if name in registry['entrypoints']:
        raise ClaudeError(f'ws claude: entrypoint {name} exists; use: ws claude refresh {name}')
    if package != 'workspace' and not (place.root / 'src' / package).is_dir():
        raise ClaudeError(f'ws claude: no package src/{package}')
    if session:
        session_id = sessions.find(place, session).id
    else:
        session_id = run_setup(place, name, setup_prompt(place, name, package), say)
    # Not held over the setup, which takes minutes: loaded again under the lock.
    with lock(place.registry_file):
        registry = load(place.registry_file)
        if name in registry['entrypoints']:
            raise ClaudeError(f'ws claude: entrypoint {name} was added meanwhile; session {session_id} is not one')
        registry['entrypoints'][name] = {'id': session_id, 'scope': package, 'created': local_now()}
        save(registry, place.registry_file)
    return f'entrypoint {bold(name)} -> {session_id}'


def tag(place: Place, name: str, value: str) -> str:
    with lock(place.registry_file):
        registry = load(place.registry_file)
        entry = registry['entrypoints'].get(name)
        if not entry:
            raise ClaudeError(f'ws claude: no entrypoint {name}')
        entry['tag'] = value
        save(registry, place.registry_file)
    return f'forks of {name} are named {value}:<topic>'


def remove(place: Place, name: str) -> str:
    with lock(place.registry_file):
        registry = load(place.registry_file)
        entry = registry['entrypoints'].pop(name, None)
        if not entry:
            raise ClaudeError(f'ws claude: no entrypoint {name}')
        save(registry, place.registry_file)
    return f'{name} is no longer an entrypoint (session {entry["id"][:8]} kept)'


def refresh(place: Place, names: list[str], say) -> bool:
    """Recreates entrypoints from the current files, in parallel, and answers their refresh requests. `say` prints
    each line; False when a setup failed (its error logged)."""
    registry = load(place.registry_file)
    unknown = [name for name in names if name not in registry['entrypoints']]
    if unknown:
        have = ', '.join(sorted(registry['entrypoints'])) or 'none'
        raise ClaudeError(f'ws claude: no entrypoint {", ".join(unknown)} (have: {have})')
    found = {s.id: s for s in sessions.every(place, False)}
    live = sessions.running(place)
    busy = [name for name in names if registry['entrypoints'][name]['id'] in live]
    if busy:
        raise ClaudeError(f'ws claude: {", ".join(busy)} running; close it first')
    with ThreadPoolExecutor(max_workers=len(names)) as pool:
        jobs = {name: pool.submit(run_setup, place, name,
                                  setup_prompt(place, name, registry['entrypoints'][name]['scope']), say)
                for name in names}
        results = {}
        for name, job in jobs.items():
            try:
                results[name] = job.result()
            except ClaudeError as error:
                log.error('%s', str(error).removeprefix('ws claude: '))
    for name, new_id in results.items():
        with lock(place.registry_file):
            registry = load(place.registry_file)
            entry = registry['entrypoints'][name]
            old = found.get(entry['id'])
            entry.update(id=new_id, created=local_now())
            answered = entry.pop('refresh_requests', [])
            save(registry, place.registry_file)
        events.write('refresh', place.root, session=new_id, name=name, entrypoint=name,
                     old_session=old.id if old else None)
        if old:
            sessions.delete(old)
        say(f'entrypoint {bold(name)} -> {new_id}' + (f' (removed {old.id[:8]})' if old else '')
            + (f'; {len(answered)} refresh request(s) answered' if answered else ''))
    return len(results) == len(names)


def describe_requests(name: str, requests: list[dict]) -> str:
    lines = [f'Entrypoint `{name}` is waiting for a refresh (`ws claude refresh {name}`):']
    lines += [f"- {r['reason']} ({r.get('by', '?')}, {r.get('at', '?')[:10]})" for r in requests]
    return '\n'.join(lines)


def request_refresh(place: Place, names: list[str], reason: str) -> str:
    """Records that an entrypoint (default: the one this session was forked from) needs a refresh."""
    if len(names) > 1:
        raise ClaudeError('ws claude: --request takes at most one entrypoint')
    with lock(place.registry_file):
        registry = load(place.registry_file)
        session_id = place.env('CLAUDE_CODE_SESSION_ID', '')
        fork = registry['forks'].get(session_id, {})
        name = names[0] if names else fork.get('entrypoint')
        if not name:
            raise ClaudeError('ws claude: name the entrypoint (this session is not a registered fork)')
        entry = registry['entrypoints'].get(name)
        if not entry:
            raise ClaudeError(f'ws claude: no entrypoint {name}')
        entry.setdefault('refresh_requests', []).append({
            'reason': reason, 'by': fork.get('name') or session_id[:8] or 'user', 'at': local_now()})
        save(registry, place.registry_file)
    return f'{name}: {len(entry["refresh_requests"])} refresh request(s) pending'


def pending_requests(place: Place) -> str:
    registry = load(place.registry_file)
    pending = [(name, e['refresh_requests']) for name, e in sorted(registry['entrypoints'].items())
               if e.get('refresh_requests')]
    lines = [describe_requests(name, requests) for name, requests in pending]
    if not pending:
        lines.append('no refresh requests; refresh entrypoints with: ws claude refresh <entrypoint>...')
    return '\n'.join(lines)


def for_start(place: Place, session_id: str) -> str | None:
    """SessionStart: what a fork is told when its entrypoint waits for a refresh, else None."""
    registry = load(place.registry_file)
    name = registry['forks'].get(session_id, {}).get('entrypoint')
    requests = registry['entrypoints'].get(name, {}).get('refresh_requests')
    if not requests:
        return None
    return (describe_requests(name, requests) + '\nThis session was forked from it: where the conversation before '
            'your first task disagrees with the current files, trust the files.')
