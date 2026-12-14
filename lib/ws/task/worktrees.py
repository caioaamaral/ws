"""The reviewer's worktrees (`ws task review prepare`): a detached git worktree at the head of a subtask's range,
where the reviewer reruns the tests on the commit it reviews, whatever the package's own checkout holds.

A review worktree is `scratchpads/<package>/wt-review-<task name>-s<N>-<short head>` in the task's workspace,
`<package>` the task's. It is scratch: `ws task review add` removes the one of the subtask and head it records, and
`ws task review prepare --clean <task>` every one of the task. Its marker, `ws-review.json` in the worktree's own git
folder (`git rev-parse --git-dir`, never in the worktree itself, which stays clean), says what it was made for and the
test command to run there; the reviewer's hook (`plugins/ws/hooks/reviewer-bash.py`) reads it to know a prepared
worktree and its command.

The test command, as the reviewer runs it (`cd <cwd> && <command>`):

  - the subtask's `test`, which its fork's stop hook runs from the workspace root: with the repository's path in it
    (relative to the workspace, or absolute) replaced by the worktree's, run from the workspace root; a command that
    does not name the repository runs in the worktree;
  - else the package's `test` in the workspace's manifest (`.ws/manifest`, `[package "<name>"] test = <command>`,
    the package the one whose `path` is the repository), run in the worktree: the workspace says how its packages are
    built and tested, whatever their kind (an extension's build before its window tests, a private display);
  - else what the stop hook runs: `ws ci` with the jobs the workspace's own ci/triggers names for the subtask's paths,
    from the workspace root (it tests the workspace's checkout, not the worktree: `source` says `ci-triggers`);
  - else none.
"""
from __future__ import annotations

import importlib.util
import json
import re
import shutil
import subprocess
from pathlib import Path

from . import TaskError, store, views
from .store import Task

PREFIX = 'wt-review-'
MARKER = 'ws-review.json'


def git(repo: Path, *args: str, check: bool = True) -> str:
    try:
        done = subprocess.run(['git', '-C', str(repo), *args], capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise TaskError(f'ws task review prepare: git {args[0]} in {repo} failed ({error})')
    if done.returncode and check:
        reason = (done.stderr.strip() or done.stdout.strip()).splitlines()
        raise TaskError(f"ws task review prepare: git {' '.join(args[:2])} in {repo}: "
                        f"{reason[-1] if reason else 'failed'}")
    return done.stdout.strip() if not done.returncode else ''


def folder(task: Task) -> Path:
    return task.place.root / 'scratchpads' / task.package


def name_of(task: Task, sid: str, head: str) -> str:
    return f'{PREFIX}{task.name}-{sid}-{head[:8]}'


def marker_of(path: Path) -> dict | None:
    """The marker of a review worktree, None when the folder is not one (no .git file, no marker)."""
    dot_git = path / '.git'
    try:
        text = dot_git.read_text() if dot_git.is_file() else ''
    except OSError:
        return None
    if not text.startswith('gitdir:'):
        return None
    admin = Path(text[len('gitdir:'):].strip())
    if not admin.is_absolute():
        admin = (path / admin).resolve()
    try:
        return json.loads((admin / MARKER).read_text())
    except (OSError, ValueError):
        return None


def stop_hook():
    """The stop hook's module (plugins/ws/hooks/task-stop.py), for its choice of jobs; None when it is not there."""
    from ..context import TOOL
    path = TOOL / 'plugins' / 'ws' / 'hooks' / 'task-stop.py'
    if not path.is_file():
        return None
    spec = importlib.util.spec_from_file_location('ws_task_stop', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def rewrite(command: str, repo_texts: list[str], path: Path) -> str:
    """The command with every path of the repository (as a whole path word, or the start of one) as the worktree's."""
    for text in sorted({t.rstrip('/') for t in repo_texts if t and t.rstrip('/') not in ('', '.')}, key=len,
                       reverse=True):
        command = re.sub(rf'(?<![\w./~-]){re.escape(text)}(?=/|[\s\'";&|)]|\Z)', str(path), command)
    return command


def manifest_test(root: Path, repo: Path) -> str | None:
    """The `test` of the manifest's package whose `path` is the repository, else None."""
    manifest = root / '.ws' / 'manifest'
    if not manifest.is_file():
        return None
    found = subprocess.run(['git', 'config', '-f', str(manifest), '--get-regexp', r'^package\..*\.(path|test)$'],
                           capture_output=True, text=True).stdout
    paths, tests = {}, {}
    for line in found.splitlines():
        key, _, value = line.partition(' ')
        name, field = key[len('package.'):].rsplit('.', 1)
        (paths if field == 'path' else tests)[name] = value.strip()
    for name, rel in paths.items():
        if tests.get(name) and (root / rel).resolve() == repo.resolve():
            return tests[name]
    return None


def test_of(task: Task, fields: dict, repo: Path, path: Path) -> dict:
    """{command, cwd, source, declared} of a review worktree (the module's doc says how it is chosen)."""
    root = task.place.root
    declared = (fields.get('test') or '').strip() or None
    if declared:
        texts = [str(repo)]
        try:
            texts.append(repo.relative_to(root).as_posix())
            texts.append('./' + repo.relative_to(root).as_posix())
        except ValueError:
            pass
        rewritten = rewrite(declared, texts, path)
        if rewritten != declared:
            return {'command': rewritten, 'cwd': str(root), 'source': 'subtask', 'declared': declared}
        return {'command': declared, 'cwd': str(path), 'source': 'subtask', 'declared': declared}
    manifest = manifest_test(root, repo)
    if manifest:
        return {'command': manifest, 'cwd': str(path), 'source': 'manifest', 'declared': manifest}
    hook = stop_hook()
    jobs = hook.trigger_jobs(root, views.as_list(fields.get('paths'))) if hook else []
    if jobs:
        return {'command': f"ws -C {root} ci {' '.join(jobs)}", 'cwd': str(root), 'source': 'ci-triggers',
                'declared': None}
    return {'command': None, 'cwd': str(path), 'source': 'none', 'declared': None}


def parse(task: Task, diff_range: str) -> tuple[Path, str, str]:
    """(repository, base, head) of `<repo path>@<base>..<head>`."""
    from .diff import parse_range
    found = parse_range(task, diff_range) if re.fullmatch(r'.+@[^@\s]+\.\.[^@\s]+', diff_range or '') else None
    if not found:
        raise TaskError('ws task review prepare: --range is <repo path>@<base>..<head>')
    repo, commits = found
    base, _, head = commits.partition('..')
    if not (repo / '.git').exists():
        raise TaskError(f'ws task review prepare: {task.place.short(repo)} is not a git repository')
    return repo, base, head


def obj_of(task: Task, sid: str, path: Path, marker: dict, reused: bool) -> dict:
    test = marker.get('test') or {}
    command, cwd = test.get('command'), test.get('cwd')
    return {'task': task.id, 'subtask': sid, 'path': str(path), 'repo': marker.get('repo'), 'base': marker.get('base'),
            'head': marker.get('head'), 'reused': reused, 'test': command, 'cwd': cwd, 'source': test.get('source'),
            'run': f'cd {cwd} && {command}' if command else None}


def prepare(task: Task, sid: str, diff_range: str):
    """Makes (or reuses) the review worktree of a subtask at the head of a range; the Result to print."""
    from .actions import Result, subtask_fields
    fields = subtask_fields(task, sid)[0]
    repo, base, head = parse(task, diff_range)
    sha = git(repo, 'rev-parse', '--verify', '--quiet', f'{head}^{{commit}}', check=False)
    if not sha:
        raise TaskError(f'ws task review prepare: {head} is not a commit of {task.place.short(repo)}')
    path = folder(task) / name_of(task, sid, sha)
    marker = marker_of(path)
    reused = bool(marker and marker.get('head') == sha
                  and git(path, 'rev-parse', 'HEAD', check=False) == sha)
    if path.exists() and not reused:
        if marker is None and any(path.iterdir()):
            raise TaskError(f'ws task review prepare: {task.place.short(path)} exists and is not a review worktree; '
                            'move it away first')
        remove(path)
    if not reused:
        path.parent.mkdir(parents=True, exist_ok=True)
        git(repo, 'worktree', 'add', '--detach', str(path), sha)
        marker = {'task': task.id, 'subtask': sid, 'repo': str(repo), 'base': base, 'head': sha,
                  'range': diff_range}
    # the test command again on reuse: the subtask's or the manifest's may have been set since
    marker['test'] = test_of(task, fields, repo, path)
    admin = Path(git(path, 'rev-parse', '--absolute-git-dir'))
    (admin / MARKER).write_text(json.dumps(marker, indent=2) + '\n')
    obj = obj_of(task, sid, path, marker, reused)
    line = str(path) + (f"\nrun: {obj['run']}" if obj['run'] else '\nno test command: the subtask has no test, the '
                        "manifest none for this repository and ci/triggers no jobs; run the package's tests the "
                        "hook allows, or say in the review that none ran (ws task subtask test, or the manifest's "
                        '`test`, gives it one)')
    return Result(line, obj)


def remove(path: Path) -> bool:
    """Removes a review worktree (its untracked files with it: it is scratch); True when it is gone."""
    marker = marker_of(path) or {}
    repo = Path(marker['repo']) if marker.get('repo') else None
    if repo and repo.is_dir():
        git(repo, 'worktree', 'remove', '--force', str(path), check=False)
    if path.exists():
        shutil.rmtree(path, ignore_errors=True)
    if repo and repo.is_dir():
        git(repo, 'worktree', 'prune', check=False)
    return not path.exists()


def of_task(task: Task, sid: str | None = None) -> list[Path]:
    """The review worktrees of a task (of one subtask with `sid`), by their names."""
    stem = f'{PREFIX}{task.name}-{sid + "-" if sid else ""}'
    base = folder(task)
    if not base.is_dir():
        return []
    found = []
    for path in sorted(base.glob(f'{stem}*')):
        rest = path.name[len(f'{PREFIX}{task.name}-'):]
        marker = marker_of(path)
        if re.fullmatch(r's\d+-[0-9a-f]+', rest) and marker and marker.get('task') == task.id:
            found.append(path)
    return found


def clean(task: Task, sid: str | None):
    from .actions import Result
    gone = [str(p) for p in of_task(task, sid) if remove(p)]
    what = f'{task.id} {sid}' if sid else task.id
    return Result(f"removed {len(gone)} review worktree{'s' if len(gone) != 1 else ''} of {what}"
                  + ''.join(f'\n  {p}' for p in gone), {'task': task.id, 'subtask': sid, 'removed': gone})


def after_review(task: Task, sid: str, diff_range: str) -> list[str]:
    """After `ws task review add`: removes the review worktree of that subtask at the range's head; warnings."""
    head = (diff_range or '').rpartition('..')[2]
    warnings = []
    for path in of_task(task, sid):
        marker = marker_of(path) or {}
        repo = Path(marker.get('repo') or '')
        sha = git(repo, 'rev-parse', '--verify', '--quiet', f'{head}^{{commit}}', check=False) if repo.is_dir() else ''
        if sha and sha == marker.get('head') and not remove(path):
            warnings.append(f'ws task review add: the review worktree {task.place.short(path)} is still there; '
                            f'remove it with: ws task review prepare --clean {task.id} {sid}')
    return warnings
