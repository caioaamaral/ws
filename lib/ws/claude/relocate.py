"""`ws claude relocate`: follow a workspace folder that was moved. Claude Code keys a project by the folder its
sessions start in, so the project folder, the `cwd` of the transcripts' records and the absolute bounds of the
registry must follow the move. Never touches a running session.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from . import events, names, sessions
from .place import ClaudeError, Place, encode_path, read_conf
from .registry import load, lock, save
from .text import dim, style


def under(value: str, root: str) -> bool:
    return value == root or value.startswith(root.rstrip('/') + '/')


def move_path(value: str, old: str, new: str, home: str) -> str | None:
    """`value` with the old root swapped for the new one (also in ~ form); None when not under the old root or
    already under the new one (a new root inside the old one would otherwise be rewritten twice)."""
    forms = [(old, new)]
    if under(old, home) and under(new, home):
        forms.append(('~' + old[len(home):], '~' + new[len(home):]))
    for old_form, new_form in forms:
        if under(value, new_form):
            return None
        if under(value, old_form):
            return new_form + value[len(old_form):]
    return None


def rewrite_cwd(record, old: str, new: str, home: str) -> int:
    """Rewrites every `cwd` field of a record, outside the message contents; returns how many changed."""
    changed = 0
    if isinstance(record, dict):
        for key, value in record.items():
            if key == 'cwd' and isinstance(value, str):
                moved = move_path(value, old, new, home)
                if moved is not None:
                    record[key] = moved
                    changed += 1
            elif key not in ('message', 'content', 'toolUseResult'):
                changed += rewrite_cwd(value, old, new, home)
    elif isinstance(record, list):
        changed = sum(rewrite_cwd(item, old, new, home) for item in record)
    return changed


def rewrite_transcript(path: Path, old: str, new: str, home: str, dry_run: bool) -> int:
    """Rewrites the `cwd` of a transcript's records (only the lines that change); keeps its times."""
    lines, changed = [], 0
    with path.open(errors='surrogateescape') as stream:
        for line in stream:
            if '"cwd"' in line:
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    record = None
                count = rewrite_cwd(record, old, new, home) if isinstance(record, dict) else 0
                if count:
                    changed += count
                    line = json.dumps(record, separators=(',', ':'), ensure_ascii=False) + '\n'
            lines.append(line)
    if changed and not dry_run:
        stat = path.stat()
        temporary = path.with_name(path.name + '.relocate')
        temporary.write_text(''.join(lines), errors='surrogateescape')
        os.utime(temporary, (stat.st_atime, stat.st_mtime))
        os.replace(temporary, path)
    return changed


def merge_folder(source: Path, target: Path, dry_run: bool, report: list[str]) -> None:
    """Moves `source` into `target`, entry by entry where both exist; leaves conflicts in `source`."""
    for item in sorted(source.iterdir()):
        destination = target / item.name
        if not destination.exists():
            if not dry_run:
                os.rename(item, destination)
        elif item.is_dir() and destination.is_dir():
            merge_folder(item, destination, dry_run, report)
        else:
            report.append(f'  conflict, kept in place: {item} (exists in {target})')
    if not dry_run and not any(source.iterdir()):
        source.rmdir()


def relocate(place: Place, old_root: str, new_root: str, dry: bool, rename_sessions: bool, say) -> None:
    """Follows the move of a workspace from old_root to new_root; `say` prints each line as it goes."""
    old = os.path.abspath(place.context.expand(old_root))
    new = os.path.abspath(place.context.expand(new_root))
    home = str(place.home)
    if old == new:
        raise ClaudeError('ws claude: the two roots are the same')
    if not Path(new).is_dir():
        raise ClaudeError(f'ws claude: no folder {new}; move the workspace first, then relocate')
    source, target = place.projects / encode_path(old), place.projects / encode_path(new)
    live = sessions.running(place)
    busy = [info.get('name') or sid[:8] for sid, info in live.items()
            if any(under(str(info.get('cwd', '')), root) for root in (old, new))
            or any((folder / f'{sid}.jsonl').exists() for folder in (source, target))]
    if busy:
        raise ClaudeError(f'ws claude: sessions of this workspace are running ({", ".join(busy)}); close them first')
    prefix = dim('(dry run) ') if dry else ''

    # (a) the Claude Code project folder
    report = []
    if source.is_dir():
        if target.exists():
            merge_folder(source, target, dry, report)
            say(f'{prefix}project folder {place.short(source)} merged into {place.short(target)}')
        else:
            if not dry:
                target.parent.mkdir(parents=True, exist_ok=True)
                os.rename(source, target)
            say(f'{prefix}project folder {place.short(source)} -> {place.short(target)}')
        for line in report:
            say(line)
    else:
        say(f'no project folder {place.short(source)}; nothing to move')
    folder = source if dry and source.is_dir() else target

    # (b) the cwd of the transcripts' records
    records = files = 0
    for path in sorted(folder.rglob('*.jsonl')) if folder.is_dir() else []:
        count = rewrite_transcript(path, old, new, home, dry)
        if count:
            records, files = records + count, files + 1
    say(f'{prefix}transcripts: cwd rewritten in {records} records of {files} files')

    # (c) absolute paths in the registry of the moved workspace
    registry_file = Path(new) / '.claude' / 'sessions.json'
    if not registry_file.is_file():
        say(f'no registry {registry_file}')
        return
    with lock(registry_file):
        _registry(place.at(new), registry_file, old, new, home, folder, live, dry, prefix, rename_sessions, say)
    events.QUEUED.clear()


def _registry(there: Place, registry_file: Path, old: str, new: str, home: str, folder: Path, live: dict, dry: bool,
              prefix: str, rename_sessions: bool, say) -> None:
    registry = load(registry_file)
    for group in ('entrypoints', 'forks'):
        for key, item in registry.get(group, {}).items():
            label = item.get('name') or key
            if isinstance(item.get('paths'), list):
                moved = [move_path(p, old, new, home) for p in item['paths']]
                if any(moved):
                    say(f'{prefix}{label} bounds: ' + ', '.join(
                        f'{p} -> {m}' for p, m in zip(item['paths'], moved) if m))
                    item['paths'] = [m or p for p, m in zip(item['paths'], moved)]
            if isinstance(item.get('handoff'), str) and move_path(item['handoff'], old, new, home):
                moved = move_path(item['handoff'], old, new, home)
                say(f'{prefix}{label} handoff: {item["handoff"]} -> {moved}')
                item['handoff'] = moved

    # optional: the Docker-style names
    if rename_sessions:
        name = read_conf(new).get('name')
        if not name:
            raise ClaudeError(f'ws claude: no workspace.name in {new}/.ws/config; cannot rename the sessions')
        mapping = names.scheme(registry, name)
        for old_name, new_name in mapping.items():
            try:
                say(prefix + names.rename(there, registry, folder, old_name, new_name, live, dry))
            except ClaudeError as error:
                say(style(f'{prefix}{old_name}: skipped, {error}', '33'))
        if not mapping:
            say('sessions: already named in the scheme')
    if not dry:
        save(registry, registry_file)
