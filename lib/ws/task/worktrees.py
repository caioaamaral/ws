"""The reviewer's worktrees (`ws task review prepare`): a detached git worktree at the head of a subtask's range,
where the reviewer reruns the tests on the commit it reviews, whatever the package's own checkout holds.

A review worktree is `scratchpads/<package>/wt-review-<task name>-s<N>-<short head>` in the task's workspace,
`<package>` the task's. It is scratch: `ws task review add` removes the one of the subtask and head it records, and
`ws task review prepare --clean <task>` every one of the task. Its marker, `ws-review.json` in the worktree's own git
folder (`git rev-parse --git-dir`, never in the worktree itself, which stays clean), says what it was made for and the
test command to run there, if any.

The reviewer works out how a package is built and tested from the package itself (its CI workflow, its README), and
runs those commands with `ws task review run`: in a sandbox (`bwrap`) where the whole machine is read-only but the
worktree, its git folder and a scratch HOME and /tmp, so a package of any kind can be built and tested there and
nothing else changes. The sandbox shows the worktree at the repository's own path too (its git folder moved to
/tmp/ws-review-git, read-only but for the worktree's own), so a command that names the repository, a ci job among
them, runs on the commit under review. The reviewer's hook (`plugins/ws/hooks/reviewer-bash.py`) allows `ws task review run` and knows
no package kind.

The test command `prepare` suggests, as the reviewer runs it (`run`):

  - the subtask's `test`, which its fork's stop hook runs from the workspace root: with the repository's path in it
    (relative to the workspace, or absolute) replaced by the worktree's, run from the workspace root; a command that
    does not name the repository runs in the worktree;
  - else what the stop hook runs: `ws ci` with the jobs the workspace's own ci/triggers names for the subtask's paths,
    from the workspace root, in the sandbox: the jobs find the worktree at the repository's path (`source` says
    `ci-triggers`). The sandbox is read-only: a job that writes into the workspace outside the worktree fails there;
  - else none: the reviewer reads the package for its commands.
"""
from __future__ import annotations

import importlib.util
import json
import re
import shlex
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
    run = None
    if command and test.get('source') in ('subtask', 'ci-triggers'):
        run = f'cd {cwd} && ws task review run --worktree {path} {shlex.quote(command)}'
    elif command:
        run = f'cd {cwd} && {command}'
    return {'task': task.id, 'subtask': sid, 'path': str(path), 'repo': marker.get('repo'), 'base': marker.get('base'),
            'head': marker.get('head'), 'reused': reused, 'test': command, 'cwd': cwd, 'source': test.get('source'),
            'run': run}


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
    line = str(path) + (f"\nrun: {obj['run']}" if obj['run'] else '\nno test command: the subtask has no test and ci/triggers no '
                        "jobs; read how the package is built and tested (its CI workflow, its README) and run "
                        f"each command with `cd {path} && ws task review run '<command>'`")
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


def of_path(path: Path) -> tuple[Path, Path] | None:
    """(worktree, its git folder) of the review worktree a folder lies in, through links too; None outside one."""
    here = path.resolve()
    for top in [here, *here.parents]:
        if top.name.startswith(PREFIX) and top.parent.parent.name == 'scratchpads' and marker_of(top) is not None:
            text = (top / '.git').read_text()
            admin = Path(text[len('gitdir:'):].strip())
            return top, (admin if admin.is_absolute() else (top / admin).resolve())
    return None


GIT_MOUNT = '/tmp/ws-review-git'


def sandbox(top: Path, admin: Path, cwd: Path, command: list[str]) -> list[str]:
    """The bwrap command line that runs `command` from `cwd` with the machine read-only but the worktree, its git
    folder, a scratch HOME (in the git folder, so it goes with the worktree; ws's state and cache there too) and a
    private /tmp; the worktree also at its repository's path (the module's doc); no display, no session bus; the
    network kept, for a package manager's install."""
    import os
    home = admin / 'ws-review-home'
    home.mkdir(exist_ok=True)
    repo = Path((marker_of(top) or {}).get('repo') or '')
    hook = stop_hook() if repo.name and (repo / '.git').is_dir() else None
    line = ['bwrap', '--ro-bind', '/', '/', '--dev', '/dev', '--tmpfs', '/dev/shm', '--proc', '/proc',
            '--tmpfs', '/tmp', '--ro-bind', str(top.parent.parent.parent), str(top.parent.parent.parent),
            '--bind', str(top), str(top)]   # the workspace (scratchpads/<package>/<worktree>'s), even under /tmp
    if hook:
        line += hook.overlay(repo, top, GIT_MOUNT, admin / 'ws-review-dotgit', admin_rw=True)
        home = Path(GIT_MOUNT) / 'worktrees' / admin.name / home.name
    else:
        line += ['--bind', str(admin), str(admin)]
    line += ['--setenv', 'HOME', str(home), '--setenv', 'TMPDIR', '/tmp',
             '--setenv', 'XDG_STATE_HOME', f'{home}/.local/state', '--setenv', 'XDG_CACHE_HOME', f'{home}/.cache',
             '--setenv', 'WS_HOME', os.environ.get('WS_HOME') or str(Path.home() / 'ws')]
    for name in ('DISPLAY', 'WAYLAND_DISPLAY', 'XAUTHORITY', 'DBUS_SESSION_BUS_ADDRESS', 'XDG_RUNTIME_DIR'):
        line += ['--unsetenv', name]
    return line + ['--unshare-pid', '--die-with-parent', '--chdir', str(cwd), '--', *command]


def run(command: list[str], cwd: Path, worktree: str | None = None) -> int:
    """Runs a command in the sandbox of a review worktree (the one given, else the one `cwd` lies in): its exit code.
    One word is a shell command line (`bash -c`), several a program and its arguments."""
    found = of_path(Path(worktree)) if worktree else of_path(cwd)
    if not found:
        raise TaskError('ws task review run: not in a review worktree; run it from the folder ws task review prepare '
                        'printed, or give --worktree <path>')
    if not command:
        raise TaskError('ws task review run: give the command to run')
    if not shutil.which('bwrap'):
        raise TaskError('ws task review run: bwrap is not installed (it keeps the run to the worktree)')
    argv = ['bash', '-c', command[0]] if len(command) == 1 else command
    return subprocess.run(sandbox(*found, cwd, argv)).returncode
