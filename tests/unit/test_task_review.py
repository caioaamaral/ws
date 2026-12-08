"""ws.task's review page on a made-up workspace with a git repository: an item's diff as hunks (`inbox diff`), the
review's comments on the answers, and the asks (`ask`, `asks`) answered by a stub that stands in for claude: the real
claude never runs here."""
import json
import re
import subprocess
import sys
import types

import pytest

from ws.context import Context
from ws.task import cli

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


def with_lead(root):
    from ws.lib import frontmatter
    from ws.task import store
    fields, body = frontmatter.read((task_dir(root) / 'task.md').read_text())
    store.write(task_dir(root) / 'task.md', {**fields, 'lead': 'robots-sim:lead'}, body, store.TASK_FIELDS)


def request_text(root):
    [request] = list((root / '.ws' / 'agents' / 'requests' / 'robots-sim--lead').glob('*.md'))
    return request.read_text()


def an_ask(root, item, aid, question, answer):
    """An ask file as ws task ask leaves it."""
    folder = task_dir(root) / 'inbox' / item / 'asks'
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f'{aid}.md').write_text(f'---\nkind: ask\nid: {aid}\nquestion: {json.dumps(question)}\n'
                                      f'status: answered\n---\n## Answer\n\n{answer}\n')


def describe_review_comments():
    def it_keeps_the_comments_in_the_item_and_lists_them_to_the_lead(ws, root, item):
        with_lead(root)
        an_ask(root, item, 'a1', 'Why is b upper case now?', 'SECRET ANSWER: x.py:2 renames it.')
        answered = data(ws, 'inbox', 'changes', 'bridge', item, '--note', 'two fixes',
                        '--comment', 'x.py:2=Keep it lower case.', '--comment', 'x.py:-2=Why drop b=1?',
                        '--comment', 'moved.txt=Rename it back.', '--from-ask', '1=a1')
        assert answered['status'] == 'changes' and answered['note'] == 'two fixes'
        assert answered['comments'] == [
            {'file': 'x.py', 'line': 2, 'side': 'new', 'text': 'Keep it lower case.', 'from_ask': 'a1'},
            {'file': 'x.py', 'line': 2, 'side': 'old', 'text': 'Why drop b=1?', 'from_ask': None},
            {'file': 'moved.txt', 'line': None, 'side': 'new', 'text': 'Rename it back.', 'from_ask': None}]
        written = (task_dir(root) / 'inbox' / f'{item}.md').read_text()
        assert 'comments: [{"file": "x.py", "line": 2, "side": "new"' in written
        assert fields_of(task_dir(root) / 'inbox' / f'{item}.md')['comments'] == answered['comments']
        text = request_text(root)
        assert 'Note: two fixes' in text and 'Comments on the diff:' in text
        assert 'x.py:2: Keep it lower case. (the user asked: "Why is b upper case now?")' in text
        assert 'x.py:-2: Why drop b=1?' in text and 'moved.txt: Rename it back.' in text
        assert 'SECRET ANSWER' not in text
        shown = json.loads(ws('show', 'bridge', '--json')[1])
        assert shown['inbox'][-1]['comments'] == answered['comments']

    def it_asks_changes_with_comments_alone_but_not_with_nothing(ws, root, item):
        code, _, err = ws('inbox', 'changes', 'bridge', item)
        assert code == 2 and '--note or --comment' in err
        answered = data(ws, 'inbox', 'changes', 'bridge', item, '--comment', 'x.py:5=Why e?')
        assert answered['note'] == '' and answered['comments'][0]['line'] == 5

    def it_takes_comments_on_approve_and_park(ws, item):
        assert data(ws, 'inbox', 'approve', 'bridge', item, '--comment', 'x.py:1=Nice.')['comments'][0]['text'] \
            == 'Nice.'
        ws('inbox', 'add', 'bridge', '--type', 'contract', '--title', 't')
        assert data(ws, 'inbox', 'park', 'bridge', 'i6', '--comment', 'any.py=later')['comments'][0]['file'] == 'any.py'

    def it_refuses_a_bad_comment(ws, root, item):
        base = ('inbox', 'changes', 'bridge', item, '--note', 'n')
        assert ws(*base, '--comment', 'x.py:2')[0] == 1                       # no text
        assert ws(*base, '--comment', 'x.py:0=zero')[0] == 1                  # no line 0
        code, _, err = ws(*base, '--comment', 'nope.py:1=not in the diff')
        assert code == 1 and 'not in the diff' in err
        assert ws(*base, '--comment', 'mv.txt:-1=the old name')[0] == 0       # a renamed file's old name


def describe_comments_from_asks():
    def it_refuses_an_ask_that_is_not_there_or_a_comment_number_out_of_range(ws, root, item):
        base = ('inbox', 'approve', 'bridge', item, '--comment', 'x.py:2=c')
        assert ws(*base, '--from-ask', '1=a1')[0] == 1                        # no such ask
        an_ask(root, item, 'a1', 'q', 'a')
        assert ws(*base, '--from-ask', '2=a1')[0] == 1                        # one comment only
        assert ws(*base, '--from-ask', 'a1')[0] == 1
        assert ws('inbox', 'approve', 'bridge', item, '--from-ask', '1=a1')[0] == 1   # no comment
        assert ws(*base, '--from-ask', '1=a1')[0] == 0


STUB = '''#!{python}
"""Stands in for claude: keeps its arguments, environment and prompt, and answers as STUB_MODE says."""
import json, os, sys, time
prompt = sys.stdin.read()
with open(os.environ['STUB_LOG'], 'a') as log:
    log.write(json.dumps({{'argv': sys.argv[1:], 'prompt': prompt, 'cwd': os.getcwd(),
                          'env': {{k: os.environ.get(k) for k in ('WS_EXPLAINER', 'WS_ASK_FILE', 'WS_TASK',
                                                                 'WS_SUBTASK', 'CLAUDE_CODE_SESSION_ID')}}}}) + '\\n')
mode = os.environ.get('STUB_MODE', 'ok')
if mode == 'fail':
    print('model overloaded', file=sys.stderr)
    sys.exit(3)
if mode == 'sleep':
    time.sleep(30)
if mode == 'empty':
    sys.exit(0)
print('Line 2 upper-cases it (x.py:2).')
'''


@pytest.fixture
def asker(root, tmp_path, capsys):
    """Runs `ws task <args>` with the stub as the explainer's claude; `.calls()` are its runs."""
    stub, log = tmp_path / 'stub-claude', tmp_path / 'stub.log'
    stub.write_text(STUB.format(python=sys.executable))
    stub.chmod(0o755)

    def run(*args, mode='ok', **extra):
        environ = {'HOME': str(root.parent.parent), 'WS_HOME': str(root.parent), 'WS_EXPLAINER_CLAUDE': str(stub),
                   'STUB_LOG': str(log), 'STUB_MODE': mode, **extra}
        code = cli.main(Context.from_environ(environ, target=str(root)), list(args))
        out, err = capsys.readouterr()
        return code, out, err
    run.calls = lambda: [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
    return run


def describe_ask():
    def it_writes_the_question_runs_the_explainer_and_keeps_its_answer(asker, root, repo, item):
        code, out, err = asker('ask', 'bridge', item, '--line', 'x.py:2', 'Why upper case?', '--json')
        assert code == 0, err
        ask = json.loads(out)
        path = task_dir(root) / 'inbox' / item / 'asks' / 'a1.md'
        assert ask == {'version': 1, 'id': 'a1', 'task': 'renderer/bridge', 'item': 'i5', 'file': 'x.py', 'line': 2,
                       'side': 'new', 'question': 'Why upper case?', 'answer': 'Line 2 upper-cases it (x.py:2).',
                       'status': 'answered', 'error': None, 'created': ask['created'], 'answered': ask['answered'],
                       'repeats': [], 'path': str(path)}
        fields = fields_of(path)
        assert fields['kind'] == 'ask' and fields['status'] == 'answered' and ask['answered'] >= ask['created']
        [call] = asker.calls()
        assert call['argv'][:6] == ['-p', '--agent', 'ws:explainer', '--tools', 'Read,Grep,Glob', '--allowed-tools']
        assert '--no-session-persistence' in call['argv'] and call['cwd'] == str(root)
        assert call['env'] == {'WS_EXPLAINER': '1', 'WS_ASK_FILE': str(path), 'WS_TASK': None, 'WS_SUBTASK': None,
                               'CLAUDE_CODE_SESSION_ID': None}

    def it_gives_the_explainer_the_hunk_the_task_the_subtasks_and_contracts_only(asker, root, repo, item):
        (task_dir(root) / 'contracts').mkdir()
        (task_dir(root) / 'contracts' / 'Points.md').write_text('# Points\n\nx, y, z in metres.\n')
        s1 = task_dir(root) / 'subtasks' / 's1.md'
        s1.write_text(s1.read_text().replace('<!-- The owning fork', 'MY NOTES\n<!-- The owning fork'))
        an_ask(root, item, 'a1', 'An earlier question?', 'AN EARLIER ANSWER')
        asker('ask', 'bridge', item, '--line', 'x.py:-2', 'What was b?')
        prompt = asker.calls()[0]['prompt']
        assert f'git -C {repo.path} diff {repo.range}' in prompt
        assert 'the removed line 2 of the old file' in prompt and '@@ -1,4 +1,5 @@\n a\n-b\n+B' in prompt
        assert 'goal: Expose the lidar' in prompt and '`subtasks/s1.md`' in prompt and 'title: adapter' in prompt
        assert 'x, y, z in metres.' in prompt and prompt.rstrip().endswith('What was b?')
        assert 'MY NOTES' not in prompt and 'AN EARLIER' not in prompt and 'subtasks/s2.md' not in prompt
        assert fields_of(task_dir(root) / 'inbox' / item / 'asks' / 'a2.md')['side'] == 'old'

    def it_asks_on_a_whole_file_or_the_whole_item(asker, root, repo, item):
        file_ask = json.loads(asker('ask', 'bridge', item, '--file', 'moved.txt', 'Why the move?', '--json')[1])
        assert (file_ask['file'], file_ask['line'], file_ask['side']) == ('moved.txt', None, 'new')
        whole = json.loads(asker('ask', 'bridge', item, 'What does it do?', '--json')[1])
        assert (whole['id'], whole['file'], whole['line'], whole['side']) == ('a2', None, None, None)
        assert '- renamed moved.txt (from mv.txt)' in asker.calls()[1]['prompt']

    def it_records_a_failure_with_its_reason(asker, root, repo, item):
        code, out, err = asker('ask', 'bridge', item, '--line', 'x.py:2', 'Why?', '--json', mode='fail')
        ask = json.loads(out)
        assert code == 1 and ask['status'] == 'failed' and ask['answer'] is None
        assert 'exit 3' in ask['error'] and 'model overloaded' in ask['error'] and 'failed' in err
        assert fields_of(task_dir(root) / 'inbox' / item / 'asks' / 'a1.md')['status'] == 'failed'
        assert 'empty answer' in json.loads(asker('ask', 'bridge', item, 'Why?', '--json', mode='empty')[1])['error']

    def it_gives_up_after_the_timeout(asker, repo, item):
        code, out, _ = asker('ask', 'bridge', item, 'Why?', '--json', mode='sleep', WS_ASK_TIMEOUT='0.5')
        assert code == 1 and 'within 0.5 s' in json.loads(out)['error']

    def it_fails_when_the_explainer_cannot_start(asker, repo, item):
        code, out, _ = asker('ask', 'bridge', item, 'Why?', WS_EXPLAINER_CLAUDE='/nonexistent/claude')
        assert code == 1 and 'did not start' in out

    def it_refuses_a_bad_place_before_writing_anything(asker, root, repo, item):
        assert asker('ask', 'bridge', item, '--line', 'x.py', 'q')[0] == 1
        assert asker('ask', 'bridge', item, '--line', 'x.py:0', 'q')[0] == 1
        assert asker('ask', 'bridge', item, '--line', 'nope.py:1', 'q')[0] == 1
        assert asker('ask', 'bridge', item, '--line', 'x.py:1', '--file', 'x.py', 'q')[0] == 2
        assert asker('ask', 'bridge', item, ' ')[0] == 1
        assert asker('ask', 'bridge', 'i99', 'q')[0] == 1
        assert asker('ask', 'bridge', 'i1', '--file', 'x.py', 'q')[0] == 1    # i1 has no range
        assert not (task_dir(root) / 'inbox' / item / 'asks').exists() and asker.calls() == []
        assert asker('ask', 'bridge', 'i1', 'What is G0?')[0] == 0            # the whole item needs no diff

    def it_sends_no_request_and_changes_no_other_file(asker, root, repo, item):
        with_lead(root)
        before = {p: p.read_bytes() for p in task_dir(root).rglob('*') if p.is_file()}
        asker('ask', 'bridge', item, 'Why?')
        after = {p: p.read_bytes() for p in task_dir(root).rglob('*') if p.is_file()}
        assert {p for p in after if p not in before} == {task_dir(root) / 'inbox' / item / 'asks' / 'a1.md'}
        assert all(after[p] == before[p] for p in before if p.name != '.lock')
        assert not (root / '.ws' / 'agents' / 'requests').exists()


def describe_asks():
    def it_lists_the_asks_oldest_first_with_the_repeats_across_items(asker, root, repo, item):
        asker('inbox', 'add', 'bridge', '--type', 'contract', '--title', 'other', '--range', f'src/driver@{repo.range}')
        asker('ask', 'bridge', item, '--line', 'x.py:2', 'Why upper case?')
        asker('ask', 'bridge', 'i6', '--line', 'x.py:2', '  why UPPER case ')
        asker('ask', 'bridge', item, 'Something else?')
        # the three asks ran within one second: make their times tell them apart
        for (iid, aid), second in ((('i5', 'a1'), 1), (('i6', 'a1'), 2), (('i5', 'a2'), 3)):
            path = task_dir(root) / 'inbox' / iid / 'asks' / f'{aid}.md'
            path.write_text(re.sub(r'^created: .*$', f'created: 2026-12-08T10:00:0{second}Z', path.read_text(),
                                   flags=re.M))
        found = json.loads(asker('asks', 'bridge', '--json')[1])
        assert found['version'] == 1
        assert [(a['item'], a['id'], a['repeats']) for a in found['asks']] == [
            ('i5', 'a1', ['i6/a1']), ('i6', 'a1', ['i5/a1']), ('i5', 'a2', [])]
        assert [a['id'] for a in json.loads(asker('asks', 'bridge', 'i5', '--json')[1])['asks']] == ['a1', 'a2']
        code, out, _ = asker('asks', 'bridge', 'i5')
        assert code == 0 and 'i5/a1  answered  x.py:2  (also asked: i6/a1)' in out and 'A: Line 2' in out
        assert asker('asks', 'bridge', 'i9')[0] == 1
        assert asker('asks', 'bridge')[0] == 0

    def it_puts_the_asks_in_the_items_json(asker, root, repo, item):
        asker('ask', 'bridge', item, 'Why?')
        shown = json.loads(asker('show', 'bridge', '--json')[1])
        entry = next(i for i in shown['inbox'] if i['id'] == item)
        assert [a['id'] for a in entry['asks']] == ['a1'] and entry['asks'][0]['answer']
        assert all(i['asks'] == [] for i in shown['inbox'] if i['id'] != item)
        listed = json.loads(asker('inbox', 'list', '--json')[1])['items']
        assert next(i for i in listed if i['id'] == item)['asks'][0]['id'] == 'a1'

    def it_quotes_an_asks_question_in_a_comment_turned_from_it(asker, root, repo, item):
        with_lead(root)
        asker('ask', 'bridge', item, '--line', 'x.py:2', 'Why upper case?')
        code, _, err = asker('inbox', 'changes', 'bridge', item, '--comment', 'x.py:2=Keep it lower.',
                             '--from-ask', '1=a1')
        assert code == 0, err
        text = request_text(root)
        assert 'x.py:2: Keep it lower. (the user asked: "Why upper case?")' in text and 'upper-cases' not in text


def describe_task_forks_and_the_asks():
    def it_refuses_ask_and_asks_to_a_fork_on_the_task(asker, root, repo, item):
        asker('ask', 'bridge', item, 'Why?')
        for extra in ({'WS_TASK': 'renderer/bridge', 'WS_SUBTASK': 's1'}, {'CLAUDE_CODE_SESSION_ID': 'f-lead'}):
            code, _, err = asker('ask', 'bridge', item, 'Me too?', **extra)
            assert code == 1 and 'stay apart from the review' in err
            assert asker('asks', 'bridge', **extra)[0] == 1
        assert len(asker.calls()) == 1

    def it_shows_a_fork_the_items_without_their_asks(asker, root, repo, item):
        asker('ask', 'bridge', item, 'SECRET QUESTION?')
        for extra in ({'WS_TASK': 'renderer/bridge'}, {'CLAUDE_CODE_SESSION_ID': 'f-1'}):
            code, out, _ = asker('show', 'bridge', '--json', **extra)
            assert code == 0 and 'SECRET' not in out
            assert all(i['asks'] == [] for i in json.loads(out)['inbox'])
            assert 'SECRET' not in asker('inbox', 'list', '--json', **extra)[1]
        assert 'SECRET' in asker('show', 'bridge', '--json')[1]

    def it_never_puts_an_ask_in_a_forks_start_context(asker, root, repo, item):
        from ws.claude import hooks
        from ws.claude.place import Place
        asker('ask', 'bridge', item, 'SECRET QUESTION?')
        place = Place(Context.from_environ({'HOME': str(root.parent.parent), 'WS_HOME': str(root.parent)},
                                           target=str(root)), root)
        for session in ('f-1', 'f-lead'):
            said = hooks.on_peers(place, json.dumps({'session_id': session, 'hook_event_name': 'SessionStart'}))
            text = json.loads(said)['hookSpecificOutput']['additionalContext']
            assert 'You work on the task' in text and 'i5' in text and 'SECRET' not in text and 'Line 2' not in text
