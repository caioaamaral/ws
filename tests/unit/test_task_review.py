"""ws.task's review page: an item's diff as hunks (`inbox diff`), on a made-up workspace with a git repository."""
import json
import subprocess
import types

import pytest

from test_task import data, fields_of, root, started, task_dir, ws  # noqa: F401 (fixtures)


def git(repo, *args):
    return subprocess.run(['git', '-C', str(repo), '-c', 'user.email=a@b', '-c', 'user.name=a', *args], check=True,
                          capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repo(root):
    """src/driver with two commits: x.py changed (b to B, e added), gone.txt deleted, mv.txt renamed, a new file with
    a space in its name, a binary file changed: `repo.path` and `repo.range`."""
    path = root / 'src' / 'driver'
    path.mkdir(parents=True)
    git(path, 'init', '-q')
    (path / 'x.py').write_text('a\nb\nc\nd\n')
    (path / 'gone.txt').write_text('old\n')
    (path / 'mv.txt').write_text('keep\nme\n')
    (path / 'bin.dat').write_bytes(b'\0\1')
    git(path, 'add', '-A')
    git(path, 'commit', '-qm', 'one')
    base = git(path, 'rev-parse', 'HEAD')
    (path / 'x.py').write_text('a\nB\nc\nd\ne\n')
    git(path, 'rm', '-q', 'gone.txt')
    git(path, 'mv', 'mv.txt', 'moved.txt')
    (path / 'my file.md').write_text('new\n')
    (path / 'bin.dat').write_bytes(b'\0\2')
    git(path, 'add', '-A')
    git(path, 'commit', '-qm', 'two')
    return types.SimpleNamespace(path=path, range=f"{base}..{git(path, 'rev-parse', 'HEAD')}")


@pytest.fixture
def item(ws, repo):
    """i5: a contract item of the started task with the repository's range."""
    started(ws)
    ws('inbox', 'add', 'bridge', '--type', 'contract', '--title', 'the reader', '--blocks', 's1',
       '--range', f'src/driver@{repo.range}')
    return 'i5'


def describe_inbox_diff():
    def it_prints_each_file_with_its_status_and_hunks(ws, repo, item):
        shown = data(ws, 'inbox', 'diff', 'bridge', item)
        assert shown['version'] == 1 and shown['task'] == 'renderer/bridge' and shown['item'] == 'i5'
        assert shown['repo'] == str(repo.path) and shown['range'] == repo.range
        files = {f['file']: f for f in shown['files']}
        assert {name: (f['status'], f['old_file']) for name, f in files.items()} == {
            'bin.dat': ('modified', None), 'gone.txt': ('deleted', None), 'moved.txt': ('renamed', 'mv.txt'),
            'my file.md': ('added', None), 'x.py': ('modified', None)}
        x = files['x.py']
        assert (x['added'], x['removed'], x['binary']) == (2, 1, False)
        [hunk] = x['hunks']
        assert hunk['header'] == '@@ -1,4 +1,5 @@'
        assert hunk['lines'] == [
            {'sign': ' ', 'old': 1, 'new': 1, 'text': 'a'},
            {'sign': '-', 'old': 2, 'new': None, 'text': 'b'},
            {'sign': '+', 'old': None, 'new': 2, 'text': 'B'},
            {'sign': ' ', 'old': 3, 'new': 3, 'text': 'c'},
            {'sign': ' ', 'old': 4, 'new': 4, 'text': 'd'},
            {'sign': '+', 'old': None, 'new': 5, 'text': 'e'}]
        assert files['bin.dat']['binary'] and files['bin.dat']['hunks'] == []
        assert files['gone.txt']['hunks'][0]['lines'] == [{'sign': '-', 'old': 1, 'new': None, 'text': 'old'}]
        assert list(files['x.py']) == ['file', 'old_file', 'status', 'added', 'removed', 'binary', 'hunks']

    def it_reads_a_line_that_looks_like_a_header_as_text(ws, root, repo):
        (repo.path / 'x.py').write_text('a\nB\nc\ndiff --git a/x b/x\n@@ -1 +1 @@\ne\n')
        git(repo.path, 'commit', '-qam', 'three')
        started(ws)
        ws('inbox', 'add', 'bridge', '--type', 'contract', '--title', 't', '--range', 'src/driver@HEAD~1..HEAD')
        [x] = data(ws, 'inbox', 'diff', 'bridge', 'i5')['files']
        assert [row['text'] for row in x['hunks'][0]['lines'] if row['sign'] == '+'] == ['diff --git a/x b/x',
                                                                                         '@@ -1 +1 @@']

    def it_prints_the_lines_with_their_numbers(ws, item):
        code, out, _ = ws('inbox', 'diff', 'bridge', item)
        assert code == 0
        assert 'renamed mv.txt -> moved.txt (+0 -0)' in out and 'modified bin.dat (binary)' in out
        assert '      2       -b' in out and '            2 +B' in out

    def it_refuses_an_item_without_a_range_or_a_range_git_cannot_read(ws, repo):
        started(ws)
        code, _, err = ws('inbox', 'diff', 'bridge', 'i1')
        assert code == 1 and 'no diff' in err
        assert ws('inbox', 'diff', 'bridge', 'i9')[0] == 1
        ws('inbox', 'add', 'bridge', '--type', 'contract', '--title', 't', '--range', 'src/driver@nope..HEAD')
        code, _, err = ws('inbox', 'diff', 'bridge', 'i5')
        assert code == 1 and 'git diff' in err
        assert json.loads(ws('show', 'bridge', '--json')[1])['inbox'][-1]['diff'] is None
