"""Peers: the running sessions whose bounds overlap a session's, in its workspace or any other the search finds. The
SessionStart and UserPromptSubmit hooks (`peers --hook`, ws.claude.hooks) tell each session about its peers. A fork
with a task (`fork --task`) sees first every running fork of the same task, overlap or not (ws.task.session.peers),
then the others by overlap, those already listed left out.
"""
from __future__ import annotations

import json
from pathlib import Path

from . import bounds, sessions
from .bounds import PATHS_OPTIONS
from .place import Place
from .registry import is_done


def other_workspaces(place: Place, workspaces: list[Path]) -> dict[Path, dict]:
    """{root: registry} of the workspaces other than this one, each registry read once."""
    found = {}
    for root in workspaces:
        if root == place.root.resolve():
            continue
        try:
            found[root] = json.loads((root / '.claude' / 'sessions.json').read_text())
        except (OSError, json.JSONDecodeError):
            found[root] = {'entrypoints': {}, 'forks': {}}
    return found


def nested_in(root, workspaces: list[Path]) -> list[Path]:
    """The workspaces strictly inside root, resolved."""
    root = Path(root).resolve()
    return [w for w in workspaces if root in w.parents]


def owner(folder, workspaces: list[Path]) -> Path | None:
    """The deepest of the workspaces that holds folder, or None."""
    folder = Path(folder).resolve()
    inside = [w for w in workspaces if folder == w or w in folder.parents]
    return max(inside, key=lambda w: len(w.parts)) if inside else None


def of(place: Place, session_id: str, registry: dict) -> list[dict]:
    """Running sessions whose bounds overlap this one's, in this workspace or any other the search finds. A session
    started in a workspace nested in another belongs to the nested one; the outer one's bounds leave it out."""
    _, _, paths, _ = bounds.of(place, session_id, registry)
    paths = bounds.absolute(paths, place.root)
    found_workspaces = place.workspaces()
    workspaces = {place.root: registry, **other_workspaces(place, found_workspaces)}
    every = list({*found_workspaces, *(Path(r).resolve() for r in workspaces)})
    by_resolved = {Path(r).resolve(): r for r in workspaces}
    entry_ids = {e['id'] for r in workspaces.values() for e in r.get('entrypoints', {}).values()}
    found = []
    for peer_id, info in sessions.running(place).items():
        if peer_id in (session_id, None) or peer_id in entry_ids:
            continue
        root = place.root
        if info.get('cwd'):
            root = by_resolved.get(owner(info['cwd'], every))
            if root is None:
                continue
        peer_registry = workspaces[root]
        if is_done(peer_registry.get('forks', {}).get(peer_id)):
            continue
        there = place.at(root) if root != place.root else place
        name, goal, peer_paths, declared = bounds.of(there, peer_id, peer_registry)
        if not bounds.overlap(paths, bounds.absolute(peer_paths, root), nested_in(place.root, every),
                              nested_in(root, every)):
            continue
        other = root != place.root
        # The live name first: a peer of another workspace renamed with /rename is synced only by its own hook.
        found.append({'id': peer_id, 'name': sessions.live_name(info) or name or info.get('name') or peer_id[:8],
                      'goal': goal, 'declared': declared,
                      'paths': bounds.absolute(peer_paths, root) if other else peer_paths,
                      'status': info.get('status', 'live'), 'cwd': info.get('cwd'),
                      'workspace': there.conf.get('name', root.name) if other else None,
                      'request': None if declared else sessions.first_request(there, peer_id, peer_registry)})
    return sorted(found, key=lambda peer: peer['name'])


def listed(place: Place, session_id: str, registry: dict) -> list[dict]:
    """The peers as `list --json` gives them."""
    return [{'id': p['id'], 'name': p['name'], 'state': p['status'], 'workspace': p.get('workspace')}
            for p in of(place, session_id, registry)]


def describe(place: Place, session_id: str, registry: dict) -> tuple[str, list[dict]]:
    """(what a session is told about itself and its peers, the peers)."""
    name, goal, paths, declared = bounds.of(place, session_id, registry)
    me = name or session_id[:8]
    lines = [f'You are the session `{me}` (id {session_id}). Your bounds: {", ".join(paths)}. '
             + (f'Your goal: {goal}.' if declared else 'You have no declared goal.')]
    lines.append(bounds.nag(place, session_id, registry) or
                 'Keep them current with `ws claude scope`: `--goal "<one line>"`; ' + PATHS_OPTIONS + '.')
    from ..task import session as task_session
    in_task = task_session.peers(place, session_id, registry, sessions.running(place))
    lines += task_session.describe_peers(in_task)
    peers = [p for p in of(place, session_id, registry) if p['id'] not in {t['id'] for t in in_task}]
    if not peers:
        lines.append('No other running session overlaps your bounds.')
        return '\n'.join(lines), in_task + peers
    lines.append('Other sessions running now whose bounds overlap yours. Do not edit files inside their bounds '
                 'without need; when you must, or when your work changes something they rely on, tell them '
                 '(SendMessage to their name) or tell the user:')
    for peer in peers:
        what = f'goal: {peer["goal"]}' if peer['declared'] else (
            f'no declared goal; first request: "{peer["request"]}"' if peer['request'] else 'no declared goal')
        where = f', in the workspace {peer["workspace"]}' if peer.get('workspace') else ''
        lines.append(f'- `{peer["name"]}` ({peer["status"]}{where}); bounds: {", ".join(peer["paths"])}; {what}')
    return '\n'.join(lines), in_task + peers
