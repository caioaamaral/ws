"""`ws claude rm` and `prune`: delete a session, the stale forks and legacy sessions, or the forks whose goal is done.
Each asks first (`confirm`), unless told yes.
"""
from __future__ import annotations

import shutil
import time

from . import events, sessions
from .place import ClaudeError, Place
from .registry import entry_ids, is_done, load, lock, save
from .text import ago, dim


def unstarted_fork(place: Place, key: str, registry: dict) -> tuple[str, dict] | None:
    """The fork quit before its first message that `key` names (its name, id or id prefix), as (id, fork), or None."""
    unstarted = sessions.unstarted_forks(place, registry)
    matches = [sid for sid in unstarted if sid == key]
    matches = matches or [sid for sid, fork in unstarted.items() if fork.get('name') == key]
    matches = matches or [sid for sid in unstarted if sid.startswith(key)]
    return (matches[0], unstarted[matches[0]]) if len(matches) == 1 else None


def drop_forks(place: Place, session_ids: list[str]) -> None:
    """Removes forks from the registry, loaded again under the lock: the caller's copy may be old by now (a confirm
    waited for the user). Saving it writes the events queued for them."""
    with lock(place.registry_file):
        registry = load(place.registry_file)
        for sid in session_ids:
            registry['forks'].pop(sid, None)
        save(registry, place.registry_file)


def remove(place: Place, key: str, yes: bool, confirm) -> str:
    registry = load(place.registry_file)
    # A fork quit before its first message has only its registry entry: removing it drops that entry, nothing else.
    # Only when no transcript answers to the same key, so a started session is never mistaken for it.
    found = unstarted_fork(place, key, registry)
    if found and not any(s.id.startswith(key) or s.scan_header().name == key for s in sessions.every(place)):
        sid, fork = found
        name = fork.get('name') or 'no name'
        if not yes and not confirm(f'drop {sid[:8]} ({name}), a fork never started?'):
            raise ClaudeError('aborted')
        events.queue('rm', place.root, session=sid, name=fork.get('name'), started=False)
        drop_forks(place, [sid])
        return f'dropped {sid[:8]} ({name}), never started: registry entry only'
    session = sessions.find(place, key)
    if session.id in entry_ids(registry):
        raise ClaudeError('ws claude: that is an entrypoint; remove it with: ws claude entrypoint remove <name>')
    if session.id in sessions.running(place):
        raise ClaudeError('ws claude: that session is running; close it first')
    if not yes and not confirm(f'delete {session.id[:8]} ({session.name or "no name"})?'):
        raise ClaudeError('aborted')
    sessions.delete(session)
    events.queue('rm', place.root, session=session.id, name=session.name)
    drop_forks(place, [session.id])
    return f'deleted {session.id[:8]}'


def prune(place: Place, days: int, yes: bool, confirm, say) -> None:
    """Deletes the stale forks and the legacy sessions (with the forks never started); `say` prints each line."""
    registry = load(place.registry_file)
    entries = entry_ids(registry)
    live = sessions.running(place)
    limit = time.time() - days * 86400
    victims = [s for s in sessions.every(place, True)
               if s.id not in entries and s.id not in live and (s.legacy or s.mtime < limit)]
    unstarted = sessions.unstarted_forks(place, registry)
    if not victims and not unstarted:
        say('nothing to prune')
        return
    for session in victims:
        session.scan_header()
        why = 'legacy' if session.legacy else f'stale, {ago(session.mtime)}'
        say(f'  {session.id[:8]}  {session.name or "(no name)":36} {why}')
    for sid, fork in unstarted.items():
        say(f'  {sid[:8]}  {fork.get("name") or "(no name)":36} never started (registry only)')
    if not yes and not confirm(f'delete these {len(victims) + len(unstarted)} sessions?'):
        raise ClaudeError('aborted')
    for sid, fork in unstarted.items():
        events.queue('rm', place.root, session=sid, name=fork.get('name'), started=False)
    for session in victims:
        sessions.delete(session)
        events.queue('rm', place.root, session=session.id, name=session.name,
                     pruned='legacy' if session.legacy else 'stale')
    for project in {s.project for s in victims if s.legacy}:
        if not any(project.glob('*.jsonl')):
            shutil.rmtree(project)
            say(f'removed {place.short(project)}')
    drop_forks(place, list(unstarted) + [session.id for session in victims])
    say(f'deleted {len(victims) + len(unstarted)} sessions')


def prune_done(place: Place, yes: bool, confirm, say) -> None:
    """Deletes the forks whose goal is done (`scope --done`). One still running is left until it exits: the user may
    give it a new goal."""
    registry = load(place.registry_file)
    entries = entry_ids(registry)
    live = sessions.running(place)
    done = {sid: fork for sid, fork in registry['forks'].items() if is_done(fork) and sid not in entries}
    waiting = {sid: fork for sid, fork in done.items() if sid in live}
    for sid, fork in waiting.items():
        say(dim(f'  {sid[:8]}  {fork.get("name") or "(no name)":36} done {fork.get("done", "?")}, still running: kept'))
    done = {sid: fork for sid, fork in done.items() if sid not in live}
    if not done:
        say('no done forks to prune')
        return
    found = {s.id: s for s in sessions.every(place, False)}
    for sid, fork in done.items():
        say(f'  {sid[:8]}  {fork.get("name") or "(no name)":36} done {fork.get("done", "?")}')
    if not yes and not confirm(f'delete these {len(done)} sessions?'):
        raise ClaudeError('aborted')
    for sid, fork in done.items():
        if sid in found:
            sessions.delete(found[sid])
        events.queue('rm', place.root, session=sid, name=fork.get('name'), pruned='done')
    drop_forks(place, list(done))
    say(f'deleted {len(done)} sessions')
