"""The markdown of the workspaces: which files are searched, the links in a file's text, and its trailer.

The search covers the instance and every workspace outside it, by real path, since `~/ws` shows workspace documents
through links. Not searched: the packages (`<workspace>/src/`), which never link to workspace documents, the
scratchpads and generated folders. A link is an inline link, a reference definition or an HTML `src`/`href`, outside
code blocks and inline code. A trackable file's trailer (from its last `<!-- trailer v1` line) is kept apart: its
links are mdtrack's, never rewritten.
"""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from typing import Callable

from ..context import Context
from ..workspace import Workspaces

SUFFIX = '.trailer.md'
PRUNE = {'.git', 'node_modules', 'build', 'install', '__pycache__', '.venv', 'sandbox', 'scratchpads'}  # generated or scratch
FENCE = re.compile(r'^\s*(```|~~~)')
INLINE_LINK = re.compile(r'(\]\(\s*<?)([^)\s>]+)')
REF_DEF = re.compile(r'^(\s{0,3}\[[^\]]+\]:\s*<?)(\S+?)(>?)(?=\s|$)')
HTML_SRC = re.compile(r'(<(?:img|a)\s+[^>]*(?:src|href)\s*=\s*["\'])([^"\']+)')
TRAILER = re.compile(r'\r?\n<!-- trailer v\d+\r?\n')


def roots(context: Context) -> tuple[list[Path], set[Path]]:
    """The folders searched (the instance, then each workspace outside it) and the packages folders skipped."""
    spaces = [workspace.root for workspace in Workspaces(context).all()]
    home = context.home.resolve()
    tops = [home] + [root for root in spaces if home not in root.parents and root != home]
    return [top for top in tops if top.is_dir()], {root / 'src' for root in spaces}


def _in_packages(path: Path, packages: set[Path]) -> bool:
    return any(package == path or package in path.parents for package in packages)


def walk(context: Context, names: set[str] | None = None) -> list[Path]:
    """Every markdown file under the roots, by its real path, packages and generated folders pruned; with names, only
    the files that contain one of them (grep's own search, much faster on large workspaces)."""
    tops, packages = roots(context)
    if names:
        excludes = [f'--exclude-dir={folder}' for folder in PRUNE]
        out = subprocess.run(['grep', '-rlF', '--include=*.md', *excludes, *[f'-e{name}' for name in names],
                              *map(str, tops)], capture_output=True, text=True).stdout.split('\n')
        files = {Path(found).resolve() for found in out if found}
        return sorted(found for found in files if not _in_packages(found, packages))
    files: set[Path] = set()
    for top in tops:
        for folder, dirs, filenames in os.walk(top):
            here = Path(folder)
            dirs[:] = [name for name in dirs if name not in PRUNE and here / name not in packages]
            files.update((here / name).resolve() for name in filenames if name.endswith('.md'))
    return sorted(files)


def split_trailer(text: str) -> tuple[str, str]:
    """(document, trailer): the trailer is the comment after the document's last line, kept byte for byte."""
    match = None
    for match in TRAILER.finditer(text):
        pass
    if match and text.rstrip().endswith('-->'):
        return text[:match.start()], text[match.start():]
    return text, ''


def map_links(text: str, fix: Callable[[str], str | None]) -> str:
    """text with fix(target) applied to every link target outside code; fix returns None to keep a target."""
    out, inside = [], None
    for line in text.split('\n'):
        match = FENCE.match(line)
        if match:
            inside = match.group(1) if inside is None else (None if match.group(1) == inside else inside)
            out.append(line)
            continue
        if inside:
            out.append(line)
            continue
        parts = re.split(r'(`+[^`]*`+)', line)  # inline code stays as it is
        for i in range(0, len(parts), 2):
            part = parts[i]
            part = INLINE_LINK.sub(lambda m: m.group(1) + (fix(m.group(2)) or m.group(2)), part)
            part = HTML_SRC.sub(lambda m: m.group(1) + (fix(m.group(2)) or m.group(2)), part)
            if i == 0:
                part = REF_DEF.sub(lambda m: m.group(1) + (fix(m.group(2)) or m.group(2)) + m.group(3), part)
            parts[i] = part
        out.append(''.join(parts))
    return '\n'.join(out)


def resolve(target: str, folder: Path, user_home: Path) -> tuple[Path, str, str] | None:
    """(real path, anchor, style) of a local link target written in folder, or None for a URL or an anchor alone;
    style is how it was written: relative, home (`~/`) or absolute."""
    if not target or target.startswith('#') or re.match(r'[a-z][a-z0-9+.-]*:', target, re.I):
        return None
    path, hash_, anchor = target.partition('#')
    if path.startswith('~/'):
        style, full = 'home', user_home / path[2:]
    elif path.startswith('/'):
        style, full = 'absolute', Path(path)
    else:
        style, full = 'relative', folder / path
    return Path(os.path.realpath(full)), hash_ + anchor, style


def write_target(real: Path, anchor: str, style: str, folder: Path, slash: bool, user_home: Path) -> str:
    """A link target to real, written from folder in the style it had."""
    if style == 'relative':
        text = os.path.relpath(real, folder)
    elif style == 'home' and user_home in real.parents:
        text = '~/' + str(real.relative_to(user_home))
    else:
        text = str(real)
    return text + ('/' if slash and not text.endswith('/') else '') + anchor
