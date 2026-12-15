"""`ws claude list`: the sessions of a workspace (or of all) as a table, or as one JSON object for tools.

The JSON is read by tools that show the sessions (the VS Code extension). Its shape is a contract, described in
doc/claude-code.md ("The list as JSON"): add fields, never rename or drop one without a new `version`.
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Iterator

from . import bounds, handoffs, peers, requests, sessions
from .inbox import channel_on
from .place import Place
from .registry import is_done, load
from .text import ago, bold, color_state, dim, iso, local_iso, plain, style

VERSION = 1


def table(place: Place, stale: bool) -> list[str]:
    registry = load(place.registry_file)
    found = sessions.every(place, include_legacy=True)
    entry_by_id = {e['id']: name for name, e in registry['entrypoints'].items()}
    by_id = {s.id: s for s in found}
    entry_by_uuid = {}
    for entry_id, name in entry_by_id.items():
        if entry_id in by_id:
            entry_by_uuid[by_id[entry_id].scan_header().first_uuid] = name
    live = sessions.running(place)

    rows = []
    for session in found:
        session.scan_header()
        kind, parent = sessions.classify(session, registry, entry_by_id, entry_by_uuid)
        state = sessions.state_of(session, live, registry['forks'].get(session.id))
        if stale and not state.startswith('stale') and kind != 'legacy':
            continue
        if kind == 'entrypoint':
            entry = registry['entrypoints'][entry_by_id[session.id]]
            label = entry_by_id[session.id] + (f" [tag {entry['tag']}]" if entry.get('tag') else '')
        else:
            label = session.name or dim('(no name)')
        if kind == 'fork':
            kind_text = f'fork of {parent}'
        elif kind == 'legacy':
            started_in = session.project.name[len(place.project.name) + 1:]
            kind_text = f'legacy (started in {started_in})'
        elif kind == 'entrypoint' and entry.get('refresh_requests'):
            kind_text = style(f"entrypoint, needs refresh ({len(entry['refresh_requests'])})", '33')
        else:
            kind_text = kind
        rows.append((kind, label, kind_text, state, ago(session.mtime), f'{session.size / 1e6:.1f} MB',
                     session.id[:8]))
    # Forks recorded but without a transcript: just started (no first message yet), or quit before one, which the
    # user resumes by forking again or drops with `ws claude rm`.
    for session_id, fork in registry['forks'].items():
        if session_id in by_id or stale:
            continue
        info = live.get(session_id)
        if is_done(fork):
            state = f"done {fork.get('done', '?')}"
        elif info:
            state = f"running ({info.get('status', 'live')}, pid {info['pid']})"
        else:
            state = 'never started'
        rows.append(('fork', fork.get('name') or dim('(no name)'), f"fork of {fork.get('entrypoint')}", state, '-',
                     '-', session_id[:8]))

    order = {'entrypoint': 0, 'fork': 1, 'session': 2, 'legacy': 3}
    rows.sort(key=lambda row: order[row[0]])
    missing = [name for name, e in registry['entrypoints'].items() if e['id'] not in by_id]

    headers = ('NAME', 'KIND', 'STATE', 'LAST', 'SIZE', 'ID')
    widths = [max([len(h)] + [len(plain(row[i + 1])) for row in rows]) for i, h in enumerate(headers)]
    lines = ['  '.join(bold(h.ljust(w)) for h, w in zip(headers, widths))]
    for row in rows:
        cells = list(row[1:])
        cells[2] = color_state(cells[2])
        lines.append('  '.join(c + ' ' * (w - len(plain(c))) for c, w in zip(cells, widths)))
    for name in missing:
        lines.append(style(f'entrypoint {name} points to a missing session; run: ws claude refresh {name}', '31'))
    return lines


def tables(place: Place, stale: bool) -> Iterator[list[str]]:
    """The table of every workspace the search finds, each under its name, one workspace at a time: those before a
    broken one are printed before it fails."""
    for index, root in enumerate(place.workspaces()):
        there = place.at(root)
        yield [('\n' if index else '') + bold(f'== {there.name}') + dim(f'  {there.short(root)}')] + table(there, stale)


def live_state(info: dict | None):
    """(state, waitingFor, statusUpdatedAt, pid) from a running session's file, or not-running when there is none.
    Claude Code writes `status` (busy, idle, waiting) and `statusUpdatedAt` (epoch milliseconds); a value it adds
    later passes through as it is, a file without `status` (an older Claude Code) reads `unknown`."""
    if not info:
        return 'not-running', None, None, None
    state = info.get('status') or 'unknown'
    updated = info.get('statusUpdatedAt') or info.get('updatedAt')
    updated = iso(updated / 1000) if isinstance(updated, (int, float)) else None
    return state, info.get('waitingFor') if state == 'waiting' else None, updated, info.get('pid')


def session_object(place: Place, session_id: str, kind: str, registry: dict, live: dict, pending: dict,
                   session=None, entrypoint=None, inferred=False, shared: peers.Shared | None = None) -> dict:
    """One session of the JSON list. `session` is its transcript (a Session), None for a fork recorded by
    `ws claude fork` that has written no transcript yet (Claude Code writes it at the first message). `shared` is
    what the peers of every session of the run read once."""
    fork = registry['forks'].get(session_id) or {}
    info = live.get(session_id)
    state, waiting_for, updated, pid = live_state(info)
    name, goal, paths, declared = bounds.of(place, session_id, registry)
    if kind == 'entrypoint':
        goal = None
    name = (sessions.live_name(info or {}) if kind != 'entrypoint' else None) or name or (
        session.name if session else None)
    if kind == 'legacy':
        paths = []
    item = {
        'id': session_id,
        'name': name,
        'kind': kind,
        'entrypoint': entrypoint or fork.get('entrypoint') if kind == 'fork' else None,
        'entrypointInferred': inferred,
        'goal': goal,
        'paths': paths,
        'pathsDeclared': bool(fork.get('paths')),
        'handoff': fork.get('handoff'),
        'prompt': fork.get('prompt'),
        'done': fork.get('done') if is_done(fork) else None,
        'state': state,
        'waitingFor': waiting_for,
        'pid': pid,
        'statusUpdatedAt': updated,
        'lastActivity': iso(session.mtime) if session else local_iso(fork.get('created')),
        'sizeBytes': session.size if session else 0,
        'transcript': session is not None,
        'pending': pending.get(session_id, 0),
        'peers': peers.listed(place, session_id, registry, shared) if info and kind != 'entrypoint' else [],
    }
    if fork.get('task'):
        # Only for a fork started with --task (ADR 0003, D8): the others keep the shape they had.
        item.update(task=fork['task'], subtask=fork.get('subtask') or '')
    return item


def workspace_object(place: Place, live: dict, shared: peers.Shared | None = None) -> dict:
    """One workspace of the JSON list: its entrypoints with their forks, the other sessions, the open requests."""
    shared = shared or peers.Shared(place, live)
    registry = load(place.registry_file)
    found = sessions.every(place, include_legacy=True)
    by_id = {s.id: s for s in found}
    entry_by_id = {e['id']: name for name, e in registry['entrypoints'].items()}
    entry_by_uuid = {by_id[i].scan_header().first_uuid: name for i, name in entry_by_id.items() if i in by_id}
    open_requests = requests.open_ones(place)
    by_name = {}
    for request in open_requests:
        if request['state'] == 'pending':
            by_name[request['for']] = by_name.get(request['for'], 0) + 1
    # Counted by name: a request is filed under its session's name.
    names = {sid: f.get('name') for sid, f in registry['forks'].items()}
    for session in found:
        names.setdefault(session.id, session.scan_header().name)
    pending = {sid: by_name[name] for sid, name in names.items() if name in by_name}

    entrypoints = {name: {'name': name, 'id': e['id'], 'tag': e.get('tag'),
                          'needsRefresh': len(e.get('refresh_requests', [])), 'missing': e['id'] not in by_id,
                          'session': None, 'forks': []}
                   for name, e in sorted(registry['entrypoints'].items())}
    others = []
    for session in found:
        session.scan_header()
        kind, parent = sessions.classify(session, registry, entry_by_id, entry_by_uuid)
        inferred = bool(parent and parent.endswith(' (inferred)'))
        parent = parent[:-len(' (inferred)')] if inferred else parent
        item = session_object(place, session.id, kind, registry, live, pending, session, parent, inferred, shared)
        if kind == 'entrypoint':
            entrypoints[entry_by_id[session.id]]['session'] = item
        elif kind == 'fork' and parent in entrypoints:
            entrypoints[parent]['forks'].append(item)
        else:
            others.append(item)
    # Forks recorded but without a transcript: just started (no first message yet), or quit before one.
    for session_id, fork in registry['forks'].items():
        if session_id in by_id:
            continue
        item = session_object(place, session_id, 'fork', registry, live, pending, shared=shared)
        (entrypoints[fork['entrypoint']]['forks'] if fork.get('entrypoint') in entrypoints else others).append(item)
    for entry in entrypoints.values():
        entry['forks'].sort(key=lambda s: s['lastActivity'] or '', reverse=True)
    conf = place.conf
    return {'name': conf.get('name') or place.root.name, 'path': str(place.root), 'group': conf.get('group'),
            'kind': conf.get('kind'), 'channel': channel_on(place), 'entrypoints': list(entrypoints.values()),
            'sessions': others, 'requests': open_requests, 'handoffs': handoffs.read_all(place, registry)}


def as_json(place: Place, every: bool) -> str:
    live = sessions.running(place)
    # One read of the workspaces, registries and peers' bounds for every session's peers (3.5 s of a 7 s run when
    # each session read them again).
    shared = peers.Shared(place, live)
    roots = shared.found if every else [place.root]
    workspaces = []
    for root in roots:
        try:
            workspaces.append(workspace_object(place.at(root), live, shared))
        except (OSError, ValueError, KeyError) as error:
            # One broken registry must not hide every other workspace from a view that lists them all.
            workspaces.append({'name': Path(root).name, 'path': str(root), 'error': f'{type(error).__name__}: {error}'})
    return json.dumps({'version': VERSION, 'generated': iso(time.time()), 'workspaces': workspaces}, indent=2)
