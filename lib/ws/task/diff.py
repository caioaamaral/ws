"""An inbox item's diff as hunks, for the review page (`ws task inbox diff`): the item's `range` front matter field
(`<repo path>@<base>..<head>`) read by `git diff`, each file with its status and each line with its numbers in the old
and the new file.

Two runs of git, with the same options so they list the files in the same order: `--raw -z` names each file and its
status without quoting, and the patch gives the hunks. Each hunk is read by the counts of its header, so a line of
text that looks like a header is never taken for one.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

from . import TaskError
from .store import Task

HUNK = re.compile(r'@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(.*)')
STATUS = {'A': 'added', 'M': 'modified', 'T': 'modified', 'D': 'deleted', 'R': 'renamed', 'C': 'added'}
OPTIONS = ['-c', 'core.quotePath=false', 'diff', '--no-color', '--no-ext-diff', '--no-textconv', '-M']


def parse_range(task: Task, text: str | None) -> tuple[Path, str] | None:
    """(the repository, `<base>..<head>`) of a `range` field, the path relative to the workspace or absolute; None
    without one."""
    if not text or '@' not in text:
        return None
    repo_text, _, commits = str(text).rpartition('@')
    repo = Path(repo_text) if Path(repo_text).is_absolute() else task.place.root / repo_text
    return repo, commits


def git(repo: Path, *args: str) -> bytes:
    try:
        done = subprocess.run(['git', '-C', str(repo), *OPTIONS, *args], capture_output=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise TaskError(f'ws task inbox diff: git diff in {repo} failed ({error})')
    if done.returncode:
        reason = done.stderr.decode(errors='replace').strip().splitlines()
        raise TaskError(f"ws task inbox diff: git diff in {repo} failed: {reason[-1] if reason else 'no reason'}")
    return done.stdout


def raw_entries(data: bytes) -> list[dict]:
    """The files of `git diff --raw -z`: [{status, file, old_file}]."""
    parts = data.decode(errors='replace').split('\0')
    out, n = [], 0
    while n < len(parts) and parts[n].startswith(':'):
        letter = parts[n].split()[-1][:1]
        if letter in ('R', 'C'):
            old, new = parts[n + 1], parts[n + 2]
            n += 3
        else:
            old = new = parts[n + 1]
            n += 2
        out.append({'file': new, 'old_file': old if letter == 'R' else None,
                    'status': STATUS.get(letter, 'modified')})
    return out


def patches(data: bytes) -> list[list[str]]:
    """The patch cut at each `diff --git` line that starts a file, outside any hunk."""
    lines = data.decode(errors='replace').split('\n')
    blocks, old_left, new_left = [], 0, 0
    for line in lines:
        if (old_left > 0 or new_left > 0) and blocks:
            blocks[-1].append(line)
            if line.startswith('-'):
                old_left -= 1
            elif line.startswith('+'):
                new_left -= 1
            elif not line.startswith('\\'):
                old_left, new_left = old_left - 1, new_left - 1
            continue
        if line.startswith('diff --git '):
            blocks.append([line])
            continue
        if blocks:
            blocks[-1].append(line)
            match = HUNK.match(line)
            if match:
                old_left = int(match[2]) if match[2] is not None else 1
                new_left = int(match[4]) if match[4] is not None else 1
    return blocks


def hunks_of(block: list[str]) -> tuple[list[dict], bool]:
    """(the hunks, binary) of one file's patch."""
    out, binary, n = [], False, 0
    while n < len(block):
        line = block[n]
        match = HUNK.match(line)
        if not match:
            if line.startswith('Binary files ') or line == 'GIT binary patch':
                binary = True
            n += 1
            continue
        old_n, new_n = int(match[1]), int(match[3])
        old_left = int(match[2]) if match[2] is not None else 1
        new_left = int(match[4]) if match[4] is not None else 1
        hunk = {'header': line, 'lines': []}
        n += 1
        while n < len(block) and (old_left > 0 or new_left > 0 or block[n].startswith('\\')):
            text = block[n]
            n += 1
            if text.startswith('\\'):
                continue   # "\ No newline at end of file"
            sign = text[:1] or ' '
            if sign == '-':
                hunk['lines'].append({'sign': '-', 'old': old_n, 'new': None, 'text': text[1:]})
                old_n, old_left = old_n + 1, old_left - 1
            elif sign == '+':
                hunk['lines'].append({'sign': '+', 'old': None, 'new': new_n, 'text': text[1:]})
                new_n, new_left = new_n + 1, new_left - 1
            else:
                hunk['lines'].append({'sign': ' ', 'old': old_n, 'new': new_n, 'text': text[1:]})
                old_n, new_n, old_left, new_left = old_n + 1, new_n + 1, old_left - 1, new_left - 1
        out.append(hunk)
    return out, binary


def read(repo: Path, commits: str) -> list[dict]:
    """The files of a diff, each {file, old_file, status, added, removed, binary, hunks}; a binary file has no hunks,
    and null for added and removed."""
    if not repo.is_dir():
        raise TaskError(f'ws task inbox diff: the repository {repo} is not there')
    entries = raw_entries(git(repo, '--raw', '-z', commits))
    blocks = patches(git(repo, '--unified=3', commits))
    files = []
    for n, entry in enumerate(entries):
        hunks, binary = hunks_of(blocks[n]) if n < len(blocks) else ([], False)
        lines = [line for hunk in hunks for line in hunk['lines']]
        files.append({**entry, 'added': None if binary else sum(1 for line in lines if line['sign'] == '+'),
                      'removed': None if binary else sum(1 for line in lines if line['sign'] == '-'),
                      'binary': binary, 'hunks': [] if binary else hunks})
    return files


def of_item(task: Task, iid: str, fields: dict) -> dict:
    """The JSON of `ws task inbox diff`; exits 1 ("no diff") for an item without a range."""
    found = parse_range(task, fields.get('range'))
    if not found:
        raise TaskError(f'ws task inbox diff: {iid} of {task.id} has no diff (no range)')
    repo, commits = found
    return {'version': 1, 'task': task.id, 'item': iid, 'repo': str(repo), 'range': commits,
            'files': read(repo, commits)}


def hunk_at(files: list[dict], name: str, line: int | None, side: str) -> tuple[dict | None, dict | None]:
    """(the file, the hunk holding the line) of a diff; the hunk is None for a whole file or a line in no hunk."""
    entry = next((f for f in files if name in (f['file'], f['old_file'])), None)
    if not entry or line is None:
        return entry, None
    key = 'new' if side == 'new' else 'old'
    for hunk in entry['hunks']:
        if any(row[key] == line for row in hunk['lines']):
            return entry, hunk
    return entry, None


def hunk_text(hunk: dict) -> str:
    return '\n'.join([hunk['header']] + [row['sign'] + row['text'] for row in hunk['lines']])


def text(shown: dict) -> str:
    """The plain form: each file's status, then its hunks with the old and new line numbers."""
    lines = [f"{shown['task']} {shown['item']}: {shown['repo']}@{shown['range']}"]
    if not shown['files']:
        lines.append('no files changed')
    for entry in shown['files']:
        name = f"{entry['old_file']} -> {entry['file']}" if entry['old_file'] else entry['file']
        detail = 'binary' if entry['binary'] else f"+{entry['added']} -{entry['removed']}"
        lines.append(f"{entry['status']} {name} ({detail})")
        for hunk in entry['hunks']:
            lines.append(f"  {hunk['header']}")
            for row in hunk['lines']:
                old = '' if row['old'] is None else row['old']
                new = '' if row['new'] is None else row['new']
                lines.append(f"  {old:>5} {new:>5} {row['sign']}{row['text']}")
    return '\n'.join(lines)
