"""`ws claude scope`: show or set a session's goal and bounds, or mark its goal done, which archives the handoff it
started from.
"""
from __future__ import annotations

import logging
import re
from pathlib import Path

from . import bounds, events, peers, sessions
from .place import ClaudeError, Place
from .registry import entry_ids, is_done, load, lock, save
from .text import bold, dim, local_now, style, today

log = logging.getLogger('ws.claude.scope')

ARCHIVE_HEADER = '| Document | Kind | Retired | Why |\n| --- | --- | --- | --- |\n'


def change(place: Place, args) -> list[str]:
    """Applies `scope`'s options (args from its parser) under the registry's lock; returns the lines to print."""
    with lock(place.registry_file):
        return _change_locked(place, args, load(place.registry_file))


def _change_locked(place: Place, args, registry: dict) -> list[str]:
    if args.session:
        session_id = sessions.find(place, args.session).id
    else:
        session_id = place.env('CLAUDE_CODE_SESSION_ID')
        if not session_id:
            raise ClaudeError('ws claude: name a session (or run this from inside one)')
    if session_id in entry_ids(registry):
        raise ClaudeError('ws claude: an entrypoint is never worked in, so it cannot be done' if args.done else
                          'ws claude: entrypoints have the bounds of their scope; set them on a fork')
    fork = registry['forks'].get(session_id)
    if fork is None:
        if not (args.goal or args.paths or args.set_paths or args.drop_paths or args.done):
            return [peers.describe(place, session_id, registry)[0].splitlines()[0]]
        session = sessions.find(place, session_id)
        fork = registry['forks'][session_id] = {'name': session.name, 'entrypoint': None, 'created': local_now()}
    if args.goal:
        fork['goal'] = args.goal
        fork.pop('status', None)
        fork.pop('done', None)
    if (args.reset_paths or args.set_paths) and (args.paths or args.drop_paths):
        raise ClaudeError('ws claude: --set-paths and --reset-paths replace the bounds; give --paths or '
                          '--drop-paths alone')
    before = bounds.of(place, session_id, registry)[2]
    if args.set_paths is not None:
        fork['paths'] = list(dict.fromkeys(args.set_paths))
    elif args.paths or args.drop_paths:
        # Added to and removed from the bounds the session has now, inherited ones included.
        unknown = [p for p in args.drop_paths or [] if p not in before]
        if unknown:
            raise ClaudeError(f'ws claude: not in the bounds: {", ".join(unknown)} (bounds: {", ".join(before)})')
        paths = [p for p in dict.fromkeys(before + (args.paths or [])) if p not in (args.drop_paths or [])]
        if not paths:
            raise ClaudeError("ws claude: that would leave no bounds; --reset-paths goes back to the entrypoint's")
        fork['paths'] = paths
    if args.reset_paths:
        fork.pop('paths', None)
    archived = None
    if args.done:
        fork.update(status='done', done=today())
        archived = archive_handoff(place, fork)
    save(registry, place.registry_file)
    name, goal, paths, declared = bounds.of(place, session_id, registry)
    if args.goal or args.paths or args.drop_paths or args.set_paths is not None or args.reset_paths:
        events.write('scope', place.root, session=session_id, name=name, goal=goal, paths=list(paths))
    if args.done:
        events.write('done', place.root, session=session_id, name=name, goal=goal, handoff=fork.get('handoff'))
    state = f'  {style("done " + fork["done"], "36")}' if is_done(fork) else ''
    lines = [f'{bold(name or session_id[:8])}  goal: {goal or dim("none")}  bounds: {", ".join(paths)}{state}']
    for what, changed in (('added', [p for p in paths if p not in before]),
                          ('removed', [p for p in before if p not in paths])):
        if changed:
            lines.append(f'{what}: {", ".join(changed)}')
    if archived:
        lines.append(f'archived the handoff to {archived}; take its row out of .claude/handoffs/README.md')
    return lines


def follow_row(place: Place, old: Path, new: Path) -> None:
    """Moves the row of mdquill's table of documents that names old to new, as `ws document mv` does; what went
    wrong, even an mdquill that cannot run, is a warning, and the move stands."""
    from ..documents import table
    try:
        problem = table.follow(place.context, old, new)
    except Exception as error:  # noqa: BLE001 - the handoff is archived already
        problem = f"{old}: its row in mdquill's table did not follow it: {error}"
    if problem:
        log.warning('%s', problem)


def archive_handoff(place: Place, fork: dict) -> str | None:
    """Archives the handoff a fork was started from (`fork --handoff`), now that its goal is done: a done document is
    never deleted (`doc/workspace-content.md`, "Done documents are archived"). It moves to `archived/` under the path
    it had in its workspace, its relative links one level deeper, and gets a row in `archived/README.md`. Returns the
    new path, or None when there is no handoff left. The registry keeps the old path, as where the fork began."""
    recorded = fork.get('handoff')
    if not recorded:
        return None
    path = Path(place.context.expand(recorded))
    path = path if path.is_absolute() else place.root / path
    if not path.is_file():
        return None
    root = next((p for p in path.parents if (p / '.ws' / 'config').is_file()), place.root)
    rel = path.relative_to(root)
    dest = root / 'archived' / rel
    if dest.exists():
        log.warning('%s exists, so the handoff stays at %s', dest, path)
        return None
    text = path.read_text()
    title = next((line[2:].strip() for line in text.splitlines() if line.startswith('# ')), rel.stem)
    title = re.sub(r'^Handoff:\s*', '', title)
    dest.parent.mkdir(parents=True, exist_ok=True)
    # One folder deeper: relative links out of the file get one more `../`.
    dest.write_text(re.sub(r'\]\((?![a-z][a-z0-9+.-]*:|#|/)', '](../', text))
    path.unlink()
    goal, title = (s.replace('|', '\\|') for s in (fork.get('goal', ''), title))
    row = (f'| [{rel.stem}]({rel.as_posix()}): {title} | handoff | {today()} '
           f'| goal of `{fork.get("name") or "a fork"}` done: {goal} |\n')
    index = root / 'archived' / 'README.md'
    lines = index.read_text().splitlines(keepends=True) if index.exists() else [f'# {root.name}: archived\n']
    header = next((i for i, line in enumerate(lines) if line.startswith('| Document | Kind | Retired | Why |')), None)
    if header is None:
        lines += ['\n', ARCHIVE_HEADER, row]
    else:
        end = header + 2
        while end < len(lines) and lines[end].startswith('|'):
            end += 1
        lines.insert(end, row)
    index.write_text(''.join(lines))
    follow_row(place, path, dest)  # last: whatever mdquill does, the archive is whole
    return dest.relative_to(root).as_posix()
