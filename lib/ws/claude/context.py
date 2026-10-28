"""`ws claude context`: what a session loaded (instructions, rules, memory) and what it read and wrote, from its
transcript, beside what a session started now would load.
"""
from __future__ import annotations

import re
from pathlib import Path

from . import sessions
from .bounds import rule_paths
from .place import Place
from .registry import load
from .text import ago, bold, color_state, dim, style, tokens


def claude_md_chain(place: Place, directory: Path) -> list[tuple[str, Path, Path | None]]:
    """CLAUDE.md files Claude Code loads for a session started in `directory`, with imports."""
    found = []
    user_file = place.claude_home / 'CLAUDE.md'
    if user_file.exists():
        found.append(('user', user_file))
    chain = []
    current = Path(directory)
    while True:
        for candidate in (current / 'CLAUDE.md', current / '.claude' / 'CLAUDE.md', current / 'CLAUDE.local.md'):
            if candidate.exists():
                chain.append(('project', candidate))
        if current.parent == current:
            break
        current = current.parent
    found += list(reversed(chain))
    result = []
    for origin, path in found:
        result.append((origin, path, None))
        for imported in re.findall(r'(?m)^\s*@(\S+)', path.read_text()):
            target = (path.parent / imported).expanduser() if not imported.startswith('~') \
                else Path(place.context.expand(imported))
            result.append(('import', target, path))
    return result


def report(place: Place, key: str, every: bool) -> list[str]:
    session = sessions.find(place, key)
    registry = load(place.registry_file)
    entry_by_id = {e['id']: name for name, e in registry['entrypoints'].items()}
    found = sessions.every(place, True)
    entry_by_uuid = {s.scan_header().first_uuid: entry_by_id[s.id] for s in found if s.id in entry_by_id}
    kind, parent = sessions.classify(session, registry, entry_by_id, entry_by_uuid)
    cwd = Path(session.cwd or place.root)
    memory_dir = session.project / 'memory'

    loaded = []
    reads, edits, memory_reads, memory_writes, skills = {}, {}, {}, {}, []
    replies = 0
    last_usage = None
    for record in session.records():
        record_type = record.get('type')
        if record_type == 'attachment':
            attachment = record.get('attachment', {})
            if attachment.get('type') == 'instructions':
                for item in attachment.get('files', []):
                    loaded.append((item.get('type'), item.get('path'), len(item.get('content', '')),
                                   record.get('timestamp')))
            elif attachment.get('type') == 'nested_memory':
                content = attachment.get('content', {})
                text = content.get('content', '') if isinstance(content, dict) else str(content)
                loaded.append(('Rule' if '/rules/' in attachment.get('path', '') else 'Nested',
                               attachment.get('path'), len(text), record.get('timestamp')))
        elif record_type == 'assistant':
            replies += 1
            message = record.get('message', {})
            if message.get('usage'):
                last_usage = message['usage']
            for block in message.get('content', []) if isinstance(message.get('content'), list) else []:
                if block.get('type') != 'tool_use':
                    continue
                tool, data = block.get('name'), block.get('input', {})
                target = data.get('file_path')
                if tool == 'Skill':
                    skills.append(data.get('skill'))
                if not target:
                    continue
                inside_memory = str(target).startswith(str(memory_dir))
                bucket = {('Read', True): memory_reads, ('Read', False): reads}.get((tool, inside_memory))
                if bucket is None and tool in ('Write', 'Edit', 'NotebookEdit'):
                    bucket = memory_writes if inside_memory else edits
                if bucket is not None:
                    bucket[target] = bucket.get(target, 0) + 1

    short = place.short
    out = [bold(f'Session {session.name or "(no name)"}') + dim(f'  {session.id}')]
    kind_text = {'entrypoint': f'entrypoint {entry_by_id.get(session.id, "")}',
                 'fork': f'fork of {parent}'}.get(kind, kind)
    out.append(f'  kind        {kind_text}')
    out.append(f'  started in  {short(cwd)}' + (f'  {dim(session.started)}' if session.started else ''))
    out.append(f'  last write  {ago(session.mtime)}   state '
               f'{color_state(sessions.state_of(session, sessions.running(place)))}')
    out.append(f'  transcript  {short(session.path)}  {session.size / 1e6:.1f} MB, {replies} replies')
    if last_usage:
        context = sum(last_usage.get(k, 0) for k in
                      ('input_tokens', 'cache_creation_input_tokens', 'cache_read_input_tokens'))
        out.append(f'  context     {context / 1000:.1f}k tokens at the last reply')

    out += ['', bold('Instructions loaded in the session') + dim('  (from the transcript)')]
    if loaded:
        width = max(len(t or '') for t, *_ in loaded)
        for type_, path, chars, when in loaded:
            out.append(f'  {(type_ or "?").ljust(width)}  {short(path)}  {dim(tokens(chars))}')
    else:
        out.append(dim('  none recorded (sessions run with -p do not record them)'))

    out += ['', bold('Instructions a session started now would get')]
    for origin, path, via in claude_md_chain(place, cwd):
        exists = path.exists()
        size = tokens(len(path.read_text())) if exists else style('missing', '31')
        note = f' (imported by {short(via)})' if via else ''
        out.append(f'  {origin:8}  {short(path)}  {dim(size)}{dim(note)}')
    for origin, rules_dir in (('user', place.claude_home / 'rules'), ('rule', cwd / '.claude' / 'rules')):
        for rule in sorted(rules_dir.glob('**/*.md')) if rules_dir.is_dir() else []:
            paths = rule_paths(rule)
            when = 'when reading ' + ', '.join(paths) if paths else 'always'
            out.append(f'  {origin:8}  {short(rule)}  {dim(tokens(len(rule.read_text())))}  {dim(when)}')
    index = memory_dir / 'MEMORY.md'
    if index.exists():
        out.append(f'  {"memory":8}  {short(index)}  {dim(tokens(len(index.read_text())))}  {dim("always (index)")}')
        for line in index.read_text().splitlines():
            match = re.match(r'-\s*\[(.+?)\]\((.+?)\)\s*[—-]?\s*(.*)', line)
            if match:
                title, file_name, hook = match.groups()
                target = memory_dir / file_name
                state = '' if target.exists() else style(' missing', '31')
                out.append(f'  {"":8}    {title}{state}  {dim(file_name)}')

    def show(title, files, limit=None):
        if not files:
            return
        out.extend(['', bold(title)])
        items = sorted(files.items(), key=lambda item: -item[1])
        for path, count in items[:limit]:
            out.append(f'  {short(path)}' + (dim(f'  x{count}') if count > 1 else ''))
        if limit and len(items) > limit:
            out.append(dim(f'  ... {len(items) - limit} more (use --all)'))

    limit = None if every else 15
    show('Memory files read', memory_reads)
    show('Memory files written', memory_writes)
    show('Files read', reads, limit)
    show('Files edited', edits, limit)
    if skills:
        out += ['', bold('Skills used') + f'  {", ".join(sorted(set(filter(None, skills))))}']
    return out
