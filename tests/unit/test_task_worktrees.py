"""ws.task's review worktrees (`ws task review prepare`) on a made-up workspace with a git repository: a detached
worktree at a range's head in scratchpads/<package>/, its test command, reused, and removed by `review add` and
`--clean`."""
import json
import shutil
import subprocess

import pytest

from ws.lib import frontmatter
from ws.task import store

from test_task import data, root, started, task_dir, ws  # noqa: F401 (fixtures)


def git(repo, *args):
    return subprocess.run(['git', '-C', str(repo), '-c', 'user.email=a@b', '-c', 'user.name=a', *args], check=True,
                          capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repo(root):
    """src/driver with two commits: (path, base, head)."""
    path = root / 'src' / 'driver'
    path.mkdir(parents=True)
    git(path, 'init', '-q')
    (path / 'x.py').write_text('a\n')
    git(path, 'add', '-A')
    git(path, 'commit', '-qm', 'one')
    base = git(path, 'rev-parse', 'HEAD')
    (path / 'x.py').write_text('b\n')
    git(path, 'commit', '-qam', 'two')
    return path, base, git(path, 'rev-parse', 'HEAD')


def set_test(root, sid, test):
    path = task_dir(root) / 'subtasks' / f'{sid}.md'
    fields, body = frontmatter.read(path.read_text())
    store.write(path, {**fields, 'test': test}, body, store.SUBTASK_FIELDS)


def wt(root, sid, head):
    return root / 'scratchpads' / 'renderer' / f'wt-review-bridge-{sid}-{head[:8]}'


def describe_review_prepare():
    def it_makes_a_detached_worktree_at_the_head(ws, root, repo):
        started(ws)
        path, base, head = repo
        made = data(ws, 'review', 'prepare', 'bridge', 's1', '--range', f'src/driver@{base}..{head}')
        assert made['path'] == str(wt(root, 's1', head)) and made['head'] == head and made['base'] == base
        assert made['repo'] == str(path) and made['reused'] is False
        assert git(made['path'], 'rev-parse', 'HEAD') == head
        assert git(made['path'], 'status', '--porcelain') == ''       # the marker is in git's folder, not the tree
        assert made['source'] == 'none' and made['test'] is None
        # the package's checkout is left where it was
        git(path, 'checkout', '-q', base)
        again = data(ws, 'review', 'prepare', 'bridge', 's1', '--range', f'src/driver@{base}..{head}')
        assert again['reused'] is True and again['path'] == made['path']

    def it_prints_the_path_first(ws, root, repo):
        started(ws)
        _, base, head = repo
        code, out, _ = ws('review', 'prepare', 'bridge', 's1', '--range', f'src/driver@{base}..{head[:10]}')
        assert code == 0 and out.splitlines()[0] == str(wt(root, 's1', head))

    def it_runs_the_subtasks_test_on_the_worktree(ws, root, repo):
        started(ws)
        _, base, head = repo
        set_test(root, 's1', 'pytest -q src/driver/tests && ruff check ./src/driver')
        made = data(ws, 'review', 'prepare', 'bridge', 's1', '--range', f'src/driver@{base}..{head}')
        here = str(wt(root, 's1', head))
        assert made['test'] == f'pytest -q {here}/tests && ruff check {here}'
        assert made['cwd'] == str(root) and made['source'] == 'subtask'
        assert made['run'] == f"cd {root} && ws task review run --worktree {here} '{made['test']}'"

    def it_runs_a_test_that_names_no_repository_in_the_worktree(ws, root, repo):
        started(ws)
        _, base, head = repo
        set_test(root, 's2', 'make check')
        made = data(ws, 'review', 'prepare', 'bridge', 's2', '--range', f'src/driver@{base}..{head}')
        assert (made['test'], made['cwd']) == ('make check', str(wt(root, 's2', head)))
        marker = json.loads((root / 'src' / 'driver' / '.git' / 'worktrees' / wt(root, 's2', head).name
                             / 'ws-review.json').read_text())
        assert marker['test']['declared'] == 'make check' and marker['subtask'] == 's2'

    def it_leaves_a_node_package_without_a_declared_test_with_none(ws, root, repo):
        started(ws)
        path, base, _ = repo
        (path / 'package.json').write_text('{}\n')
        git(path, 'add', '-A')
        git(path, 'commit', '-qm', 'node')
        head = git(path, 'rev-parse', 'HEAD')
        made = data(ws, 'review', 'prepare', 'bridge', 's1', '--range', f'src/driver@{base}..{head}')
        assert (made['test'], made['source']) == (None, 'none')

    def it_runs_the_ci_jobs_the_triggers_name(ws, root, repo):
        started(ws)
        _, base, head = repo
        (root / 'ci').mkdir()
        (root / 'ci' / 'triggers').write_text('src/a/* driver-tests\n')
        made = data(ws, 'review', 'prepare', 'bridge', 's1', '--range', f'src/driver@{base}..{head}')
        assert made['source'] == 'ci-triggers' and made['test'].endswith(' ci driver-tests')
        assert made['run'] == f"cd {root} && ws task review run --worktree {made['path']} '{made['test']}'"

    def it_refuses_what_it_cannot_prepare(ws, root, repo):
        started(ws)
        _, base, head = repo
        assert ws('review', 'prepare', 'bridge', 's1', '--range', f'{base}..{head}')[0] == 1       # no repository
        assert ws('review', 'prepare', 'bridge', 's1', '--range', f'src/none@{base}..{head}')[0] == 1
        assert ws('review', 'prepare', 'bridge', 's1', '--range', f'src/driver@{base}..nope')[0] == 1
        assert ws('review', 'prepare', 'bridge', 's9', '--range', f'src/driver@{base}..{head}')[0] == 1
        assert ws('review', 'prepare', 'bridge', 's1')[0] == 2
        assert ws('review', 'prepare', 'bridge', '--clean', '--range', f'src/driver@{base}..{head}')[0] == 2
        stray = wt(root, 's1', head)
        stray.mkdir(parents=True)
        (stray / 'mine.txt').write_text('x')
        code, _, err = ws('review', 'prepare', 'bridge', 's1', '--range', f'src/driver@{base}..{head}')
        assert code == 1 and 'not a review worktree' in err and (stray / 'mine.txt').is_file()


def describe_removing_review_worktrees():
    def it_removes_the_reviewed_one_once_the_review_is_recorded(ws, root, repo):
        started(ws)
        _, base, head = repo
        data(ws, 'review', 'prepare', 'bridge', 's1', '--range', f'src/driver@{base}..{head}')
        data(ws, 'review', 'prepare', 'bridge', 's1', '--range', f'src/driver@{base}..{base}')
        data(ws, 'review', 'prepare', 'bridge', 's2', '--range', f'src/driver@{base}..{head}')
        (wt(root, 's1', head) / 'node_modules').mkdir()      # what a test run leaves
        code, _, err = ws('review', 'add', 'bridge', '--subtask', 's1', '--range', f'src/driver@{base}..{head}',
                          '--verdict', 'pass')
        assert code == 0 and not err
        assert not wt(root, 's1', head).exists()
        assert wt(root, 's1', base).is_dir() and wt(root, 's2', head).is_dir()
        assert str(wt(root, 's1', head)) not in git(root / 'src' / 'driver', 'worktree', 'list')

    def it_cleans_every_one_of_a_task(ws, root, repo):
        started(ws)
        _, base, head = repo
        data(ws, 'review', 'prepare', 'bridge', 's1', '--range', f'src/driver@{base}..{head}')
        data(ws, 'review', 'prepare', 'bridge', 's2', '--range', f'src/driver@{base}..{head}')
        (root / 'scratchpads' / 'renderer' / 'wt-review-other').mkdir()
        assert data(ws, 'review', 'prepare', 'bridge', 's2', '--clean')['removed'] == [str(wt(root, 's2', head))]
        code, out, _ = ws('review', 'prepare', 'bridge', '--clean')
        assert code == 0 and 'removed 1 review worktree of renderer/bridge' in out
        assert not wt(root, 's1', head).exists() and (root / 'scratchpads' / 'renderer' / 'wt-review-other').is_dir()
        assert git(root / 'src' / 'driver', 'worktree', 'list').count('\n') == 0


def bwrap_works():
    return bool(shutil.which('bwrap')) and subprocess.run(
        ['bwrap', '--ro-bind', '/', '/', '--', 'true'], capture_output=True).returncode == 0


def describe_review_run():
    @pytest.mark.skipif(not bwrap_works(), reason='bwrap cannot make a sandbox here')
    def it_writes_in_the_worktree_and_nowhere_else(ws, root, repo, monkeypatch):
        started(ws)
        _, base, head = repo
        made = data(ws, 'review', 'prepare', 'bridge', 's1', '--range', f'src/driver@{base}..{head}')
        path = made['path']
        monkeypatch.chdir(path)
        code, _, _ = ws('review', 'run', 'touch built && echo "$HOME" > home && test -z "$DISPLAY"')
        assert code == 0 and (wt(root, 's1', head) / 'built').exists()
        assert '/ws-review-home' in (wt(root, 's1', head) / 'home').read_text()
        # outside the worktree nothing is written: refused (read-only), or kept in the sandbox's own /tmp when the
        # workspace is under /tmp, as here
        ws('review', 'run', f'touch {root}/outside {root}/src/driver/x.py')
        assert not (root / 'outside').exists() and (root / 'src' / 'driver' / 'x.py').read_text() == 'b\n'
        code, _, _ = ws('review', 'run', 'touch /usr/outside')
        assert code != 0
        code, _, _ = ws('review', 'run', '--', 'sh', '-c', 'exit 3')
        assert code == 3

    @pytest.mark.skipif(not bwrap_works(), reason='bwrap cannot make a sandbox here')
    def it_takes_the_worktree_from_an_option_and_runs_from_the_folder(ws, root, repo, monkeypatch):
        started(ws)
        _, base, head = repo
        made = data(ws, 'review', 'prepare', 'bridge', 's1', '--range', f'src/driver@{base}..{head}')
        monkeypatch.chdir(root)
        code, _, _ = ws('review', 'run', '--worktree', made['path'], f'pwd > {made["path"]}/where')
        assert code == 0 and (wt(root, 's1', head) / 'where').read_text().strip() == str(root)

    @pytest.mark.skipif(not bwrap_works(), reason='bwrap cannot make a sandbox here')
    def it_shows_the_worktree_at_the_repositorys_path(ws, root, repo, monkeypatch):
        started(ws)
        path, base, head = repo
        made = data(ws, 'review', 'prepare', 'bridge', 's1', '--range', f'src/driver@{head}..{base}')
        monkeypatch.chdir(root)
        code, _, _ = ws('review', 'run', '--worktree', made['path'],
                        f'grep -qx a src/driver/x.py && git -C src/driver rev-parse HEAD > {made["path"]}/seen '
                        f'&& git -C {made["path"]} status --porcelain --untracked-files=no > {made["path"]}/status')
        assert code == 0 and (wt(root, 's1', base) / 'seen').read_text().strip() == base
        assert (wt(root, 's1', base) / 'status').read_text() == ''
        assert (path / 'x.py').read_text() == 'b\n' and git(path, 'rev-parse', 'HEAD') == head

    @pytest.mark.skipif(not bwrap_works() or not shutil.which('ws'), reason='no bwrap sandbox or no ws on PATH')
    def it_runs_the_ci_jobs_the_triggers_name_on_the_worktree(ws, root, repo, monkeypatch):
        started(ws)
        _, base, head = repo
        (root / 'ci' / 'jobs').mkdir(parents=True)
        (root / 'ci' / 'triggers').write_text('src/a/* driver-tests\n')
        job = root / 'ci' / 'jobs' / 'driver-tests.sh'
        job.write_text('#!/usr/bin/env bash\ngrep -qx a "$WS_ROOT/src/driver/x.py"\n')
        job.chmod(0o755)
        made = data(ws, 'review', 'prepare', 'bridge', 's1', '--range', f'src/driver@{head}..{base}')
        assert made['source'] == 'ci-triggers'
        monkeypatch.chdir(made['cwd'])
        assert ws('review', 'run', '--worktree', made['path'], made['test'])[0] == 0    # x.py is 'a' at base only

    def it_refuses_outside_a_review_worktree(ws, root, monkeypatch):
        started(ws)
        monkeypatch.chdir(root)
        code, _, err = ws('review', 'run', 'true')
        assert code == 1 and 'not in a review worktree' in err

    def it_prints_a_run_line_through_the_sandbox_for_the_subtasks_test(ws, root, repo):
        started(ws)
        _, base, head = repo
        set_test(root, 's2', 'make check')
        made = data(ws, 'review', 'prepare', 'bridge', 's2', '--range', f'src/driver@{base}..{head}')
        assert made['run'] == f"cd {made['path']} && ws task review run --worktree {made['path']} 'make check'"

