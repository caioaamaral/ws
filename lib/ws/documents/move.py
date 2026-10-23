"""Moving a document (a file or a folder) with every link to it rewritten.

`plan` reads everything first, against the files' present places: the files that link to the document, and the moved
files' own relative links, which must keep their targets. `apply` then moves (with `git mv` for a file git tracks in the
same repository, the moved files that repository ignores where they land then taken out of the index), writes the
rewritten files and, for a move to `<name>.trailer.md`, runs `mdtrack init`; each moved document takes its row in
mdquill's table along (`ws.documents.table`). A trackable file whose links changed needs a round (`mdtrack commit`):
`Move.rounds` lists them.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from . import INSTALL, DocumentError, table
from .markdown import SUFFIX, map_links, resolve, split_trailer, walk, write_target
from ..context import Context


def moved(real: Path, old: Path, new: Path) -> Path | None:
    """Where real is after old moves to new, or None when the move does not concern it."""
    if real == old:
        return new
    if old in real.parents:
        return new / real.relative_to(old)
    return None


def rewrite(text: str, here: Path, there: Path, old: Path, new: Path, user_home: Path) -> str:
    """The text of a file that was at here and will be at there, its links to old pointed at new, and when the file
    itself moves, its other relative links kept on their targets."""
    document, trailer = split_trailer(text)

    def fix(target: str) -> str | None:
        found = resolve(target, here.parent, user_home)
        if not found:
            return None
        real, anchor, style = found
        goes = moved(real, old, new)
        if goes is None and (there == here or style != 'relative' or not real.exists()):
            return None
        result = write_target(goes or real, anchor, style, there.parent, target.split('#')[0].endswith('/'),
                              user_home)
        return result if result != target else None

    return map_links(document, fix) + trailer


class Move:
    """A move planned: old and new by real path; step, where the file lands before `mdtrack init` names it new;
    edits, each file's new place and text; others, the files that link to it and stay where they are."""

    __slots__ = ('old', 'new', 'step', 'init', 'edits', 'others')

    def __init__(self, old: Path, new: Path, init: bool, edits: dict[Path, tuple[Path, str]]):
        self.old, self.new, self.init, self.edits = old, new, init, edits
        self.step = new.with_name(new.name[:-len(SUFFIX)] + '.md') if init else new
        self.others = sorted(path for path in edits if moved(path, old, new) is None)

    @property
    def rounds(self) -> list[Path]:
        """The trackable files whose links changed: each needs `mdtrack commit`."""
        return [path for path in self.others if path.name.endswith(SUFFIX)]


def plan(context: Context, old_arg: str, new_arg: str) -> Move:
    old = Path(os.path.realpath(old_arg))
    if not os.path.lexists(old_arg) or not old.exists():
        raise DocumentError(f'{old_arg}: no such file or folder')
    new = Path(os.path.realpath(new_arg))
    if new_arg.endswith('/') or new.is_dir():
        new = new / old.name
    if new.exists():
        raise DocumentError(f'{new}: already exists')
    if old in new.parents:
        raise DocumentError(f'{new}: inside {old_arg}')
    init = old.is_file() and new.name.endswith(SUFFIX) and not old.name.endswith(SUFFIX)
    if init and not shutil.which('mdtrack', path=context.environ.get('PATH')):
        raise DocumentError(f'a move to {new.name} runs mdtrack init, and mdtrack is not installed: '
                            f'{INSTALL["mdtrack"]}')
    if init and split_trailer(old.read_text(errors='ignore'))[1]:
        init = False  # already has a trailer (mdnotes' notes): a plain move

    inside = [old] if old.is_file() else sorted(path for path in old.rglob('*.md') if path.is_file())
    candidates = set(walk(context, {old.name})) | {path.resolve() for path in inside}
    edits = {}
    for path in sorted(candidates):
        if not path.is_file():
            continue
        text = path.read_text(errors='ignore')
        there = moved(path, old, new) or path
        result = rewrite(text, path, there, old, new, context.user_home)
        if result != text:
            edits[path] = (there, result)
    return Move(old, new, init, edits)


def _git(*args: str, stdin: str | None = None) -> subprocess.CompletedProcess:
    """git, a path read as itself, never as a pattern (a document may be named `n[1].md`); `check-ignore` takes paths
    only, and refuses the option."""
    literal = [] if 'check-ignore' in args else ['--literal-pathspecs']
    return subprocess.run(['git', *literal, *args], capture_output=True, text=True, input=stdin)


def _move_file(old: Path, new: Path) -> str | None:
    """Move with `git mv` when git tracks old in the repository new is in; that repository's top, else None."""
    new.parent.mkdir(parents=True, exist_ok=True)
    top_old = _git('-C', str(old.parent), 'rev-parse', '--show-toplevel')
    top_new = _git('-C', str(new.parent), 'rev-parse', '--show-toplevel')
    same = top_old.returncode == 0 and top_old.stdout == top_new.stdout
    if not same or not _git('-C', str(old.parent), 'ls-files', '--', old.name).stdout.strip():
        shutil.move(str(old), str(new))
        return None
    top = top_old.stdout.strip()
    done = _git('-C', top, 'mv', '--', str(old), str(new))
    if done.returncode:
        raise DocumentError(f'git -C {top} mv -- {old} {new}: {done.stderr.strip()}')
    return top


def _untrack_ignored(top: str, new: Path) -> None:
    """Take out of the index the moved files the repository ignores where they now are (the instance's whiteboards):
    `git mv` stages them all. Asked per file once the move is done, so git sees the folders as they are."""
    staged = _git('-C', top, 'ls-files', '-z', '--', str(new)).stdout
    ignored = _git('-C', top, 'check-ignore', '--no-index', '--stdin', '-z', stdin=staged).stdout.split('\0')
    ignored = [path for path in ignored if path]
    if ignored:
        done = _git('-C', top, 'rm', '-q', '--cached', '--', *ignored)
        if done.returncode:
            raise DocumentError(f'git -C {top} rm --cached: {done.stderr.strip()} (the move is done; these stay staged '
                                f'though ignored: {", ".join(ignored)})')


def apply(context: Context, move: Move) -> list[str]:
    """Move, rewrite and make trackable; returns what mdquill could not do for a moved document's row."""
    top = _move_file(move.old, move.step)
    for path, (_, result) in move.edits.items():
        if moved(path, move.old, move.new) is not None:
            moved(path, move.old, move.step).write_text(result)
    if move.init:
        out = subprocess.run(['mdtrack', 'init', str(move.step)], capture_output=True, text=True, env=context.environ)
        if out.returncode:
            raise DocumentError(f'mdtrack init {move.step}: {out.stderr.strip()} (the file is moved, as '
                                f'{move.step.name})')
    for path in move.others:
        path.write_text(move.edits[path][1])
    if move.new.is_file():
        pairs = [(move.old, move.new)]
    else:
        pairs = [(move.old / path.relative_to(move.new), path) for path in sorted(move.new.rglob('*.md'))
                 if not any(part.startswith('.') for part in path.relative_to(move.new).parts)]
    problems = []
    for old, new in pairs:
        problem = table.follow(context, old, new)
        if problem and problem not in problems:
            problems.append(problem)
        if problem == table.OLDER:
            break
    if top:
        _untrack_ignored(top, move.new)
    return problems
