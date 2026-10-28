"""Session names, which follow Docker's: <workspace>[/<package>][:<topic>]. The workspace's entrypoint is named after
workspace.name of its .ws/config, a package's is <workspace>/<package>, and their forks <entrypoint>:<topic>.

A rename reaches the registry, the transcript (the records Claude Code appends when a session is renamed), the brief
and the requests; a /rename inside a running fork is taken by its next hook (sync).
"""
from __future__ import annotations

import json
import os
import re
import shlex
from pathlib import Path

from . import briefs, events, requests, sessions
from .place import ClaudeError, Place
from .registry import load, lock, save


def entrypoint_name(place: Place, scope: str) -> str:
    """<workspace> for the workspace, <workspace>/<package-with-dashes> for a package."""
    if scope == 'workspace':
        return place.name
    return f"{place.name}/{scope.replace('_', '-')}"


def fork_name(entrypoint: str, entry: dict, topic: str) -> str:
    """<entrypoint>:<topic> (or <tag>:<topic> when the entrypoint has a tag); a topic with a colon is the name."""
    if ':' in topic:
        return topic
    return f"{entry.get('tag') or entrypoint}:{topic}"


def taken(registry: dict) -> set[str]:
    return set(registry['entrypoints']) | {f.get('name') for f in registry['forks'].values() if f.get('name')}


def refused(registry: dict, session_id: str, name: str) -> str | None:
    """Why a fork may not take `name` from /rename, or None: it must read `<entrypoint or tag>:<topic>` and be free."""
    prefixes = set(registry['entrypoints']) | {e['tag'] for e in registry['entrypoints'].values() if e.get('tag')}
    prefix, colon, topic = name.rpartition(':')
    if not colon or prefix not in prefixes or not re.fullmatch(r'[a-z0-9][a-z0-9._-]*', topic):
        return (f'it does not read <entrypoint>:<topic> with an entrypoint of this workspace '
                f'({", ".join(sorted(prefixes))}) and a topic in lower case, digits, dots or dashes')
    if name in registry['entrypoints'] or any(f.get('name') == name for i, f in registry['forks'].items()
                                              if i != session_id):
        return 'another session has that name'
    return None


def sync(place: Place, registry: dict) -> dict[str, str]:
    """A fork renamed with /rename keeps its old name in the registry: take the live one, and move its brief, when
    the name is valid and free. Saves when one changed; returns {session id: why its new name was refused}. Updates
    `registry` in place to what was saved."""
    live = sessions.running(place)
    # Most prompts have no rename to take: those leave the lock alone.
    if not any((fork := registry['forks'].get(sid)) and sessions.live_name(info)
               and fork.get('name') != sessions.live_name(info) for sid, info in live.items()):
        return {}
    try:
        with lock(place.registry_file):
            # Loaded again under the lock: another session's hook may have taken the same /rename meanwhile.
            registry.clear()
            registry.update(load(place.registry_file))
            return _sync_locked(place, registry)
    except OSError:  # a registry that cannot be written: the rename waits, the hook still speaks
        registry.clear()
        registry.update(load(place.registry_file))
        return {}


def _sync_locked(place: Place, registry: dict) -> dict[str, str]:
    changed, why = False, {}
    for session_id, info in sessions.running(place).items():
        fork, name = registry['forks'].get(session_id), sessions.live_name(info)
        if not (fork and name and fork.get('name') != name):
            continue
        reason = refused(registry, session_id, name)
        if reason:
            why[session_id] = (f'Your /rename to `{name}` was not taken by ws: {reason}. ws still names you '
                               f'`{fork.get("name")}`; /rename again with a valid name.')
            continue
        old = fork.get('name')
        if old:
            briefs.move(place, old, name)
            requests.move(place, old, name)
        fork['name'] = name
        events.queue('rename', place.root, session=session_id, name=name, old_name=old, kind='fork')
        changed = True
    if changed:
        save(registry, place.registry_file)
    return why


def export(place: Place, session_id: str, registry: dict) -> None:
    """Gives the session's shell commands its name, WS_SESSION_NAME, which mdtrack and mdnotes (0.2.0 on) sign with:
    Claude Code runs the file $CLAUDE_ENV_FILE, which a SessionStart hook appends to, ahead of the session's shell
    commands. Claude Code gives the file to SessionStart hooks only (2.1.303), so a /rename or a `ws claude rename`
    reaches the shell commands at the session's next start; the line is written again only when the name changed."""
    env_file, fork = place.env('CLAUDE_ENV_FILE'), registry['forks'].get(session_id)
    # A fork without a name (a plain session that ran `scope`) exports none: mdtrack then signs as it would unset.
    if not env_file or not fork or not fork.get('name'):
        return
    line = f"export WS_SESSION_NAME={shlex.quote(fork['name'])}\n"
    try:
        with open(env_file, 'a+') as f:
            f.seek(0)
            text = f.read()
            said = [entry + '\n' for entry in text.splitlines() if entry.startswith('export WS_SESSION_NAME=')]
            if not said or said[-1] != line:
                # Another hook's last line may lack its newline: the export goes on a line of its own.
                f.write(('\n' if text and not text.endswith('\n') else '') + line)
    except OSError:
        pass


def append_title(path: Path, name: str, session_id: str) -> None:
    """Appends the records Claude Code writes when a session is renamed; keeps the transcript's times."""
    stat = path.stat()
    text = path.read_bytes()
    with path.open('a') as stream:
        if text and not text.endswith(b'\n'):
            stream.write('\n')
        for record in ({'type': 'custom-title', 'customTitle': name, 'sessionId': session_id},
                       {'type': 'agent-name', 'agentName': name, 'sessionId': session_id}):
            stream.write(json.dumps(record, separators=(',', ':'), ensure_ascii=False) + '\n')
    os.utime(path, (stat.st_atime, stat.st_mtime))


def resolve(registry: dict, folder: Path, key: str) -> tuple[str, str, str | None]:
    """(kind, session id, current name) of an entrypoint, a fork or a session of `folder`, by name, id or prefix."""
    if key in registry['entrypoints']:
        return 'entrypoint', registry['entrypoints'][key]['id'], key
    forks = [i for i, f in registry['forks'].items() if f.get('name') == key]
    if len(forks) > 1:
        raise ClaudeError(f'ws claude: several forks are named {key!r}; name one by its id')
    if forks:
        return 'fork', forks[0], key
    found = [sessions.Session(path) for path in Path(folder).glob('*.jsonl')]
    matches = ([s for s in found if s.id == key] or [s for s in found if s.id.startswith(key)]
               or [s for s in found if s.scan_header().name == key])
    if len(matches) != 1:
        raise ClaudeError(f'ws claude: {"no" if not matches else "more than one"} session matches {key!r}')
    session = matches[0].scan_header()
    for name, entry in registry['entrypoints'].items():
        if entry['id'] == session.id:
            return 'entrypoint', session.id, name
    fork = registry['forks'].get(session.id)
    return ('fork' if fork else 'session'), session.id, (fork or {}).get('name') or session.name


def rename(place: Place, registry: dict, folder: Path, old: str, new: str, live: dict, dry_run: bool = False) -> str:
    """Renames in `registry` (the caller saves it) and in the transcript under `folder`; returns what it did. The
    brief and the requests are those of `place`."""
    kind, session_id, current = resolve(registry, folder, old)
    if not new or new.strip() != new:
        raise ClaudeError(f'ws claude: bad name {new!r}')
    if new == current:
        return f'{kind} {current}: already named so'
    if new in taken(registry):
        raise ClaudeError(f'ws claude: a session named {new} exists')
    if session_id in live:
        raise ClaudeError(f'ws claude: {current} is running; close it, rename it, then `ws claude resume {new}` '
                          '(or rename it from inside with /rename)')
    if not dry_run:
        if kind == 'entrypoint':
            registry['entrypoints'][new] = registry['entrypoints'].pop(current)
            for fork in registry['forks'].values():
                if fork.get('entrypoint') == current:
                    fork['entrypoint'] = new
        elif kind == 'fork':
            registry['forks'][session_id]['name'] = new
        moved_brief = briefs.move(place, current, new)
        requests.move(place, current, new)
        events.queue('rename', place.root, session=session_id, name=new, old_name=current, kind=kind)
    else:
        moved_brief = None
    transcript = Path(folder) / f'{session_id}.jsonl'
    if transcript.exists():
        if not dry_run:
            append_title(transcript, new, session_id)
        where = 'registry and transcript' if kind != 'session' else 'transcript'
    else:
        where = 'registry (no transcript)'
    return f'{kind} {current} -> {new} ({where}{", brief" if moved_brief else ""})'


def scheme(registry: dict, name: str) -> dict[str, str]:
    """{old: new} names of a registry in the Docker scheme of the workspace `name`."""
    mapping = {}
    for old, entry in registry['entrypoints'].items():
        if entry.get('scope') == 'workspace':
            mapping[old] = name
        elif entry.get('scope'):
            mapping[old] = f"{name}/{entry['scope'].replace('_', '-')}"
    for fork in registry['forks'].values():
        old, parent = fork.get('name'), fork.get('entrypoint')
        if old and ':' in old and parent in registry['entrypoints']:
            mapping[old] = f'{mapping.get(parent, parent)}:{old.split(":", 1)[1]}'
    return {old: new for old, new in mapping.items() if old != new}
