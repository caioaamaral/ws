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


def read_registry(root: Path) -> dict:
    """The registry of another workspace, read as it is on disk; an empty one when it does not read."""
    try:
        return json.loads((root / '.claude' / 'sessions.json').read_text())
    except (OSError, json.JSONDecodeError):
        return {'entrypoints': {}, 'forks': {}}


def nested_in(root, workspaces: list[Path]) -> list[Path]:
    """The workspaces strictly inside root, resolved."""
    root = Path(root).resolve()
    return [w for w in workspaces if root in w.parents]


def owner(folder, workspaces: list[Path]) -> Path | None:
    """The deepest of the workspaces that holds folder, or None."""
    folder = Path(folder).resolve()
    inside = [w for w in workspaces if folder == w or w in folder.parents]
    return max(inside, key=lambda w: len(w.parts)) if inside else None


class Shared:
    """What the peers of many sessions in one run read once (`ws claude list` asks for those of every running
    session): the running sessions, the workspaces the search finds, their registries, and per peer its bounds
    resolved through links. A call passes its own workspace's registry, which wins over the one read here, and a
    peer's bounds are kept with the registry they came from, so every call sees what it would see alone."""

    def __init__(self, place: Place, running: dict | None = None):
        self.running = sessions.running(place) if running is None else running
        self.found = place.workspaces()
        self.registries: dict[Path, dict] = {}
        self.places: dict[Path, Place] = {}
        self.owners: dict[str, Path | None] = {}
        self.nested: dict[Path, list] = {}
        self.peers: dict[tuple[str, str], dict] = {}
        self.bound_forms: dict[str, tuple[list[str], list[str]]] = {}

    def forms(self, paths) -> list:
        """bounds.forms, each bound resolved through links once per run."""
        for path in map(str, paths):
            if path not in self.bound_forms:
                self.bound_forms[path] = bounds.forms([path])[0]
        return [self.bound_forms[str(path)] for path in paths]

    def registry(self, root: Path) -> dict:
        """The registry of a workspace other than the caller's, read once."""
        if root not in self.registries:
            self.registries[root] = read_registry(root)
        return self.registries[root]

    def place(self, place: Place, root: Path) -> Place:
        if root not in self.places:
            self.places[root] = place.at(root)
        return self.places[root]

    def owner(self, cwd: str, every: list[Path]) -> Path | None:
        if cwd not in self.owners:
            self.owners[cwd] = owner(cwd, every)
        return self.owners[cwd]

    def nested_forms(self, root: Path, every: list[Path]) -> list:
        if root not in self.nested:
            self.nested[root] = self.forms(nested_in(root, every))
        return self.nested[root]

    def peer(self, there: Place, root, peer_id: str, registry: dict) -> dict:
        """A peer's (name, goal, paths, declared), its bounds' forms and its first request (read when asked), for
        the registry given."""
        key = (str(root), peer_id)
        found = self.peers.get(key)
        if found is None or found['registry'] is not registry:
            name, goal, paths, declared = bounds.of(there, peer_id, registry)
            found = self.peers[key] = {'registry': registry, 'bounds': (name, goal, paths, declared),
                                       'forms': self.forms(bounds.absolute(paths, root))}
        return found

    def request(self, there: Place, root, peer_id: str, registry: dict) -> str | None:
        found = self.peer(there, root, peer_id, registry)
        if 'request' not in found:
            found['request'] = sessions.first_request(there, peer_id, registry)
        return found['request']


def of(place: Place, session_id: str, registry: dict, shared: Shared | None = None) -> list[dict]:
    """Running sessions whose bounds overlap this one's, in this workspace or any other the search finds. A session
    started in a workspace nested in another belongs to the nested one; the outer one's bounds leave it out. A run
    that asks for the peers of many sessions passes one Shared to every call."""
    shared = shared or Shared(place)
    _, _, paths, _ = bounds.of(place, session_id, registry)
    mine = shared.forms(bounds.absolute(paths, place.root))
    here = place.root.resolve()
    # Keyed as before by place.root for this workspace and the resolved root for the others: bounds are made
    # absolute on that key.
    workspaces = {place.root: registry, **{root: shared.registry(root) for root in shared.found if root != here}}
    every = list({*shared.found, *(Path(r).resolve() for r in workspaces)})
    by_resolved = {Path(r).resolve(): r for r in workspaces}
    entry_ids = {e['id'] for r in workspaces.values() for e in r.get('entrypoints', {}).values()}
    nested_here = shared.nested_forms(here, every)
    found = []
    for peer_id, info in shared.running.items():
        if peer_id in (session_id, None) or peer_id in entry_ids:
            continue
        root = place.root
        if info.get('cwd'):
            root = by_resolved.get(shared.owner(info['cwd'], every))
            if root is None:
                continue
        peer_registry = workspaces[root]
        if is_done(peer_registry.get('forks', {}).get(peer_id)):
            continue
        there = shared.place(place, root) if root != place.root else place
        peer = shared.peer(there, root, peer_id, peer_registry)
        name, goal, peer_paths, declared = peer['bounds']
        if not bounds.overlap_forms(mine, peer['forms'], nested_here,
                                    shared.nested_forms(Path(root).resolve(), every)):
            continue
        other = root != place.root
        # The live name first: a peer of another workspace renamed with /rename is synced only by its own hook.
        found.append({'id': peer_id, 'name': sessions.live_name(info) or name or info.get('name') or peer_id[:8],
                      'goal': goal, 'declared': declared,
                      'paths': bounds.absolute(peer_paths, root) if other else peer_paths,
                      'status': info.get('status', 'live'), 'cwd': info.get('cwd'),
                      'workspace': there.conf.get('name', root.name) if other else None,
                      'request': None if declared else shared.request(there, root, peer_id, peer_registry)})
    return sorted(found, key=lambda peer: peer['name'])


def listed(place: Place, session_id: str, registry: dict, shared: Shared | None = None) -> list[dict]:
    """The peers as `list --json` gives them."""
    return [{'id': p['id'], 'name': p['name'], 'state': p['status'], 'workspace': p.get('workspace')}
            for p in of(place, session_id, registry, shared)]


def describe(place: Place, session_id: str, registry: dict, shared: Shared | None = None) -> tuple[str, list[dict]]:
    """(what a session is told about itself and its peers, the peers)."""
    shared = shared or Shared(place)
    name, goal, paths, declared = bounds.of(place, session_id, registry)
    me = name or session_id[:8]
    lines = [f'You are the session `{me}` (id {session_id}). Your bounds: {", ".join(paths)}. '
             + (f'Your goal: {goal}.' if declared else 'You have no declared goal.')]
    lines.append(bounds.nag(place, session_id, registry) or
                 'Keep them current with `ws claude scope`: `--goal "<one line>"`; ' + PATHS_OPTIONS + '.')
    from ..task import session as task_session
    in_task = task_session.peers(place, session_id, registry, shared.running)
    lines += task_session.describe_peers(in_task)
    peers = [p for p in of(place, session_id, registry, shared) if p['id'] not in {t['id'] for t in in_task}]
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
