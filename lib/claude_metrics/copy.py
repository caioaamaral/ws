"""The copies: transcripts from Claude Code's folder, and the files with a trailer from every workspace.

A transcript only grows, so its copy is replaced when the source is longer: the new copy holds the old one. A file
with a trailer can change anywhere, so each change gets a copy of its own, named by its time and hash.
"""
import hashlib
import os
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from . import common

PROJECTS = Path.home() / '.claude' / 'projects'
SKIP_DIRS = {'.git', 'node_modules', 'metrics', '.local', 'build', 'install', '.cache', '.venv', '__pycache__'}


def _copy_if_grown(source, dest):
    try:
        size = source.stat().st_size
    except OSError:
        return False
    if dest.exists() and dest.stat().st_size >= size:
        return False
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=dest.parent, prefix=f'.{dest.name}.')
    os.close(fd)
    try:
        shutil.copyfile(source, tmp)
        os.replace(tmp, dest)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return True


def copy_transcript(path, metrics):
    """Copy one session's transcript and its subagents' into `<metrics>/raw/transcripts/<project>/`."""
    path = Path(path)
    dest_dir = Path(metrics) / 'raw' / 'transcripts' / path.parent.name
    copied = int(_copy_if_grown(path, dest_dir / path.name))
    subagents = path.with_suffix('') / 'subagents'
    if subagents.is_dir():
        for item in sorted(subagents.iterdir()):
            if item.is_file():
                copied += _copy_if_grown(item, dest_dir / path.stem / 'subagents' / item.name)
    return copied


def _cwd_of(path):
    for _, record in common.read_jsonl(path):
        if record.get('cwd'):
            return record['cwd']
    return None


def copy_transcripts(projects=PROJECTS, session=None):
    """Copy every transcript that grew since its last copy, or only `session`'s, each into the metrics of the
    workspace it ran in."""
    copied, roots = 0, None
    for project in sorted(Path(projects).iterdir()) if Path(projects).is_dir() else []:
        for path in sorted(project.glob(f'{session}.jsonl' if session else '*.jsonl')):
            cwd = _cwd_of(path)
            if cwd and roots is None:
                roots = common.workspaces()
            workspace = common.workspace_of_path(cwd, roots) if cwd else common.ws_home()
            copied += copy_transcript(path, common.metrics_of(workspace))
    return copied


def trailer_files(root, nested):
    """Every `*.trailer.md` under `root`, leaving out the workspaces nested in it and folders of build output."""
    nested = {Path(n).resolve() for n in nested}
    for folder, dirs, files in os.walk(root):
        here = Path(folder)
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and (here / d).resolve() not in nested]
        for name in files:
            if name.endswith('.trailer.md'):
                yield here / name


def copy_docs():
    """Copy each file with a trailer that changed since its last copy into `<ws>/metrics/raw/docs/<path>/`."""
    roots = [root for _, root in common.workspaces()]
    copied = 0
    for root in roots:
        nested = [other for other in roots if other != root and root in other.parents]
        metrics = common.metrics_of(root)
        for path in trailer_files(root, nested):
            try:
                data = path.read_bytes()
            except OSError:
                continue
            digest = hashlib.sha256(data).hexdigest()[:12]
            folder = metrics / 'raw' / 'docs' / path.relative_to(root)
            # Only the last copy counts: a file back to an earlier content is a change too.
            last = max(folder.glob('*.md'), key=lambda p: (p.stat().st_mtime_ns, p.name), default=None) \
                if folder.is_dir() else None
            if last and last.name.endswith(f'-{digest}.md'):
                continue
            folder.mkdir(parents=True, exist_ok=True)
            stamp = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).strftime('%Y-%m-%dT%H-%M-%SZ')
            (folder / f'{stamp}-{digest}.md').write_bytes(data)
            copied += 1
    return copied
