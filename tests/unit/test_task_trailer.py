"""ws.task with trackable files: task.md, the subtasks and the inbox items made `<name>.trailer.md` by mdtrack, their
trailer kept byte for byte, a task written before still read, and the paths ws task show gives; a round recorded for
each file a command changes, a note written meanwhile kept, and nothing left of a command whose mdtrack init fails."""
import contextlib
import errno
import fcntl
import json
import os
import shutil
import subprocess
import sys
import threading
import time

import pytest

from ws.claude import registry, sessions
from ws.context import Context
from ws.task import cli, store

# A fake mdtrack: `init <file>` renames <name>.md to <name>.trailer.md and adds a trailer, and fails for a file whose
# path holds $FAKE_INIT_FAILS; `commit -m <message> --round <id> <file>` adds a line to the file `rounds` beside it.
FAKE_MDTRACK = f'''#!{sys.executable}
import os, sys
from pathlib import Path
if sys.argv[1:2] == ['commit']:
    with open(Path(sys.argv[0]).with_name('rounds'), 'a') as out:
        out.write('\\t'.join([sys.argv[3], sys.argv[5], sys.argv[6]]) + '\\n')
    sys.exit(0)
if sys.argv[1:2] != ['init']:
    sys.exit(2)
path = Path(sys.argv[2])
if os.environ.get('FAKE_INIT_FAILS') and os.environ['FAKE_INIT_FAILS'] in str(path):
    sys.exit('mdtrack: init failed')
text = path.read_text().rstrip('\\n') + '\\n\\n<!-- trailer v1\\n# history\\n## first version\\nabc\\n-->\\n'
path.with_name(path.name[:-3] + '.trailer.md').write_text(text)
path.unlink()
'''
NOTES = ('<!-- trailer v1\n# history\n## first version\nabc\n# notes\n## b9da8d2\nquote: lidar\n'
         'before: ---\\nkind: task\\n\n- user: why?\n-->\n')


@pytest.fixture
def root(tmp_path, monkeypatch):
    root = tmp_path / 'home' / 'ws' / 'robots-sim'
    (root / '.ws').mkdir(parents=True)
    (root / '.claude').mkdir()
    (root / '.ws' / 'config').write_text('[workspace]\n\tname = robots-sim\n')
    registry.save({'entrypoints': {'robots-sim': {'id': 'e-1', 'scope': 'workspace'}}, 'forks': {}},
                  root / '.claude' / 'sessions.json')
    monkeypatch.setattr(sessions, 'running', lambda place: {})
    return root


@pytest.fixture
def tools(tmp_path):
    folder = tmp_path / 'bin'
    folder.mkdir()
    (folder / 'mdtrack').write_text(FAKE_MDTRACK)
    (folder / 'mdtrack').chmod(0o755)
    return folder


@pytest.fixture
def ws(root, tools, capsys):
    """Runs `ws task <args> --json` with the fake mdtrack on PATH (`mdtrack=False`: without it): the JSON; with
    `fails=<text>`, the fake's init fails on a path holding it, and the command must fail: its stderr."""
    def run(*args, mdtrack=True, fails=None, path=None, env=None):
        environ = {'HOME': str(root.parent.parent), 'WS_HOME': str(root.parent),
                   'PATH': path or (str(tools) if mdtrack else str(tools.parent / 'none')), **(env or {})}
        if fails:
            environ['FAKE_INIT_FAILS'] = fails
        code = cli.main(Context.from_environ(environ, target=str(root)), [*args, '--json'])
        out, err = capsys.readouterr()
        if fails:
            assert code == 1, out
            return err
        assert code == 0, err
        return json.loads(out)
    return run


def rounds(tools):
    """The rounds the fake mdtrack recorded, then forgets them: (message, round id, file name) each."""
    log = tools / 'rounds'
    found = [tuple(line.split('\t')) for line in log.read_text().splitlines()] if log.is_file() else []
    log.unlink(missing_ok=True)
    return [(message, round_id, os.path.basename(file)) for message, round_id, file in found]


def files_of(root):
    return sorted(str(p.relative_to(folder_of(root))) for p in folder_of(root).rglob('*') if p.is_file())


def folder_of(root):
    return root / 'tasks' / 'renderer' / 'bridge'


def started(ws, **given):
    ws('new', 'bridge', '--package', 'renderer', '--goal', 'Expose the lidar', '--accept', 'reaches', **given)
    ws('subtask', 'propose', 'bridge', '--title', 'adapter', '--why', 'the framework side', **given)


def describe_migrate():
    def it_makes_every_plain_file_of_an_old_task_trackable(ws, root, tools):
        started(ws, mdtrack=False)
        ws('inbox', 'add', 'bridge', '--type', 'gate', '--gate', 'G0', '--title', 'the spec', mdtrack=False)
        assert files_of(root) == ['.lock', 'inbox/i1.md', 'inbox/i2.md', 'subtasks/s1.md', 'task.md']
        before = (folder_of(root) / 'inbox' / 'i2.md').read_text()
        rounds(tools)
        done = ws('migrate', 'bridge')
        assert len(done['tasks'][0]['tracked']) == 4
        assert files_of(root) == ['.lock', 'inbox/i1.trailer.md', 'inbox/i2.trailer.md', 'subtasks/s1.trailer.md',
                                  'task.trailer.md']
        assert store.split((folder_of(root) / 'inbox' / 'i2.trailer.md').read_text())[0] == before
        assert rounds(tools) == [], "init's round holds the text: no commit after it"
        assert ws('show', 'bridge')['task']['file'] == str(folder_of(root) / 'task.trailer.md')

    def it_leaves_a_trackable_task_as_it_is(ws, root, tools):
        started(ws)
        text = (folder_of(root) / 'task.trailer.md').read_text()
        assert ws('migrate')['tasks'] == [{'task': 'renderer/bridge', 'tracked': []}]
        assert (folder_of(root) / 'task.trailer.md').read_text() == text

    def it_tracks_only_what_is_still_plain(ws, root):
        started(ws)
        ws('inbox', 'add', 'bridge', '--type', 'gate', '--gate', 'G0', '--title', 'the spec', mdtrack=False)
        assert ws('migrate', 'bridge')['tasks'][0]['tracked'] == [str(folder_of(root) / 'inbox' / 'i2.trailer.md')]

    def it_waits_for_the_tasks_lock(ws, root, tools):
        started(ws, mdtrack=False)
        environ = {'HOME': str(root.parent.parent), 'WS_HOME': str(root.parent), 'PATH': str(tools)}
        fd = os.open(folder_of(root) / '.lock', os.O_RDWR)
        fcntl.flock(fd, fcntl.LOCK_EX)   # another ws task command holds the task
        codes = []
        runner = threading.Thread(target=lambda: codes.append(
            cli.main(Context.from_environ(environ, target=str(root)), ['migrate', 'bridge'])))
        runner.start()
        try:
            time.sleep(0.5)
            assert codes == [] and (folder_of(root) / 'task.md').is_file(), 'migrate went on under another lock'
        finally:
            os.close(fd)   # releases the lock
        runner.join(10)
        assert codes == [0]
        assert files_of(root) == ['.lock', 'inbox/i1.trailer.md', 'subtasks/s1.trailer.md', 'task.trailer.md']

    def it_refuses_without_mdtrack(ws, root, capsys):
        started(ws, mdtrack=False)
        environ = {'HOME': str(root.parent.parent), 'WS_HOME': str(root.parent), 'PATH': str(root / 'none')}
        assert cli.main(Context.from_environ(environ, target=str(root)), ['migrate', 'bridge']) == 1
        assert 'mdtrack is not installed' in capsys.readouterr().err
        assert (folder_of(root) / 'task.md').is_file()


def describe_trackable_files():
    def it_makes_the_task_the_subtasks_and_the_items_trackable(ws, root):
        started(ws)
        ws('inbox', 'add', 'bridge', '--type', 'gate', '--gate', 'G0', '--title', 'the spec')
        names = sorted(str(p.relative_to(folder_of(root))) for p in folder_of(root).rglob('*.md'))
        assert names == ['inbox/i1.trailer.md', 'inbox/i2.trailer.md', 'subtasks/s1.trailer.md', 'task.trailer.md']

    def it_gives_each_file_in_show(ws, root):
        started(ws)
        shown = ws('show', 'bridge')
        folder = folder_of(root)
        assert shown['task']['path'] == str(folder)
        assert shown['task']['file'] == str(folder / 'task.trailer.md')
        assert shown['subtasks'][0]['path'] == str(folder / 'subtasks' / 's1.trailer.md')
        assert shown['inbox'][0]['path'] == str(folder / 'inbox' / 'i1.trailer.md')

    def it_keeps_the_trailer_byte_for_byte_through_every_write(ws, root):
        started(ws)
        folder = folder_of(root)
        for path in (folder / 'task.trailer.md', folder / 'inbox' / 'i1.trailer.md'):
            text = path.read_text()
            path.write_text(text[:text.index('<!-- trailer v1')] + NOTES)
        ws('inbox', 'add', 'bridge', '--type', 'gate', '--gate', 'G0', '--title', 'the spec')
        ws('inbox', 'approve', 'bridge', 'i2')
        ws('subtask', 'approve', 'bridge', 's1')
        for path in (folder / 'task.trailer.md', folder / 'inbox' / 'i1.trailer.md'):
            text = path.read_text()
            assert text.endswith('\n\n' + NOTES) and text.count('<!-- trailer v1') == 1
        assert ws('show', 'bridge')['task']['gates']['G0']['status'] == 'approved'
        assert ws('show', 'bridge')['inbox'][0]['body'].endswith('Bounds: the entrypoint\'s bounds.')

    def it_keeps_files_plain_without_mdtrack(ws, root):
        started(ws, mdtrack=False)
        assert (folder_of(root) / 'task.md').is_file() and (folder_of(root) / 'subtasks' / 's1.md').is_file()
        assert ws('show', 'bridge', mdtrack=False)['task']['file'] == str(folder_of(root) / 'task.md')


def describe_a_task_written_before():
    def it_reads_and_writes_plain_files_and_numbers_after_both(ws, root):
        started(ws, mdtrack=False)
        ws('inbox', 'add', 'bridge', '--type', 'gate', '--gate', 'G0', '--title', 'the spec')
        folder = folder_of(root)
        assert (folder / 'inbox' / 'i2.trailer.md').is_file() and (folder / 'inbox' / 'i1.md').is_file()
        ws('inbox', 'approve', 'bridge', 'i2')
        assert (folder / 'task.md').is_file() and not (folder / 'task.trailer.md').exists()
        assert [i['id'] for i in ws('show', 'bridge')['inbox']] == ['i1', 'i2']
        ws('subtask', 'propose', 'bridge', '--title', 'endpoint', '--why', 'the device side')
        assert (folder / 'subtasks' / 's2.trailer.md').is_file() and (folder / 'inbox' / 'i3.trailer.md').is_file()

    def it_reads_a_file_converted_by_hand(ws, root, tools):
        started(ws, mdtrack=False)
        folder = folder_of(root)
        os.system(f'PATH={tools} mdtrack init {folder / "task.md"}')
        assert ws('show', 'bridge')['task']['file'] == str(folder / 'task.trailer.md')
        assert ws('list')['tasks'][0]['id'] == 'renderer/bridge'


def describe_rounds():
    def it_records_one_round_per_file_changed_named_after_the_command(ws, root, tools):
        started(ws)
        rounds(tools)
        ws('inbox', 'approve', 'bridge', 'i1')
        recorded = rounds(tools)
        assert {name for _, _, name in recorded} == {'i1.trailer.md', 's1.trailer.md'}
        assert {message for message, _, _ in recorded} == {'ws task inbox approve'}
        assert len({round_id for _, round_id, _ in recorded}) == 1

    def it_records_a_round_for_a_new_file_written_again_after_init(ws, root, tools):
        started(ws)
        rounds(tools)
        ws('inbox', 'add', 'bridge', '--type', 'gate', '--gate', 'G0', '--title', 'the spec')
        assert ('ws task inbox add', 'task.trailer.md') in {(m, name) for m, _, name in rounds(tools)}

    def it_records_none_for_a_command_that_changes_nothing(ws, root, tools):
        started(ws)
        rounds(tools)
        ws('show', 'bridge')
        ws('subtask', 'test', 'bridge', 's1', 'true')
        ws('subtask', 'test', 'bridge', 's1', 'true')
        assert [name for _, _, name in rounds(tools)] == ['s1.trailer.md']

    @pytest.mark.skipif(not shutil.which('mdtrack'), reason='mdtrack is not installed')
    def it_leaves_every_file_matching_its_last_round_with_the_real_mdtrack(ws, root):
        real = f'{os.path.dirname(shutil.which("mdtrack"))}:{os.environ.get("PATH", "")}'
        started(ws, path=real)
        ws('inbox', 'add', 'bridge', '--type', 'gate', '--gate', 'G0', '--title', 'the spec', path=real)
        ws('inbox', 'approve', 'bridge', 'i2', path=real)
        ws('subtask', 'approve', 'bridge', 's1', path=real)
        for path in folder_of(root).rglob('*.trailer.md'):
            done = subprocess.run(['mdtrack', 'check', str(path)], capture_output=True, text=True)
            assert done.returncode == 0, done.stdout + done.stderr


def describe_a_note_written_meanwhile():
    def it_keeps_a_note_mdnotes_wrote_between_the_read_and_the_rename(ws, root, monkeypatch):
        started(ws)
        subtask = folder_of(root) / 'subtasks' / 's1.trailer.md'
        split = store.split
        written = []

        def split_then_note(text):   # mdnotes writing its note while ws task writes the subtask
            found = split(text)
            if not written and sys._getframe(1).f_code.co_name == 'write' and 'kind: subtask' in text:
                written.append(True)
                subtask.write_text(found[0].rstrip('\n') + '\n\n' + NOTES)
            return found
        monkeypatch.setattr(store, 'split', split_then_note)
        ws('subtask', 'approve', 'bridge', 's1')
        assert written
        text = subtask.read_text()
        assert text.endswith('\n\n' + NOTES) and 'status: active' in text


def describe_a_failed_init():
    def it_leaves_no_subtask_and_no_item_of_a_failed_proposal(ws, root):
        started(ws)
        before = files_of(root)
        err = ws('subtask', 'propose', 'bridge', '--title', 'endpoint', '--why', 'the device side', fails='inbox/i2')
        assert 'mdtrack init' in err
        assert files_of(root) == before
        assert [s['id'] for s in ws('show', 'bridge')['subtasks']] == ['s1']

    def it_leaves_no_item_of_a_failed_inbox_add(ws, root):
        started(ws)
        before = files_of(root)
        ws('inbox', 'add', 'bridge', '--type', 'gate', '--gate', 'G0', '--title', 'the spec', fails='inbox/i2')
        assert files_of(root) == before

    def it_leaves_no_task_of_a_failed_new(ws, root):
        ws('new', 'bridge', '--package', 'renderer', '--goal', 'Expose the lidar', fails='task.md')
        assert [p.name for p in folder_of(root).iterdir()] == ['.lock']
        assert ws('list')['tasks'] == []
        started(ws)
        assert (folder_of(root) / 'task.trailer.md').is_file()

    def it_lets_a_new_waiting_on_the_lock_make_the_task_after_a_failed_new(ws, root, tools, monkeypatch):
        ws_command = store.__file__.rsplit('/lib/', 1)[0] + '/bin/ws'
        environ = {'HOME': str(root.parent.parent), 'WS_HOME': str(root.parent), 'PATH': str(tools)}
        create, second = store.create, []

        def create_after_a_second_new(path):   # a second `ws task new` reaches the lock before task.md is made
            if path.name == 'task.md' and not second:
                second.append(subprocess.Popen(
                    [sys.executable, ws_command, '-C', str(root), 'task', 'new', 'bridge', '--package', 'renderer',
                     '--goal', 'second'], env=environ, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True))
                inode = os.stat(path.parent / '.lock').st_ino
                for _ in range(200):   # until /proc/locks shows a process waiting (`->`) on the lock's inode
                    if any('->' in line and f':{inode} ' in line for line in open('/proc/locks')):
                        break
                    time.sleep(0.05)
                else:
                    raise AssertionError('the second ws task new never waited on the lock')
            create(path)
        monkeypatch.setattr(store, 'create', create_after_a_second_new)
        ws('new', 'bridge', '--package', 'renderer', '--goal', 'Expose the lidar', fails='task.md')
        out, err = second[0].communicate(timeout=30)
        assert second[0].returncode == 0, err
        assert store.read(folder_of(root) / 'task.trailer.md')[0]['goal'] == 'second'


def write_notes(path, count):
    """Another writer of a trailer file, as mdnotes is from mdtrailer 0.3.0 on, <count> times: takes the flock of the
    file's folder on a descriptor of its own (flock separates descriptors, even in one process), reads the file, adds
    a note to its trailer and renames the new text over it."""
    for i in range(count):
        with held(path):
            text = path.read_text()
            at = text.rindex('-->')
            temporary = path.with_name(f'.writer-{i}')
            temporary.write_text(text[:at] + f'## n{i}\nquote: lidar\n- user: note {i}\n' + text[at:])
            os.replace(temporary, path)


@contextlib.contextmanager
def held(path):
    """Holds the trailer lock of `path`, as another writer would."""
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def describe_the_trailer_lock():
    def it_waits_for_another_writer_and_keeps_the_note_it_wrote(ws, root):
        started(ws)
        subtask = folder_of(root) / 'subtasks' / 's1.trailer.md'
        done = []
        with held(subtask):
            before = subtask.read_text()
            writer = threading.Thread(target=lambda: done.append(ws('subtask', 'approve', 'bridge', 's1')))
            writer.start()
            time.sleep(0.5)
            assert subtask.read_text() == before, 'ws task wrote while another writer held the lock'
            document, _ = store.split(before)
            subtask.write_text(document.rstrip('\n') + '\n\n' + NOTES)   # mdnotes, while ws task waits
        writer.join(10)
        assert done
        text = subtask.read_text()
        assert text.endswith('\n\n' + NOTES) and 'status: active' in text

    def it_gives_up_and_writes_nothing(ws, root):
        started(ws)
        subtask = folder_of(root) / 'subtasks' / 's1.trailer.md'
        before = subtask.read_text()
        with held(subtask):
            err = ws('subtask', 'approve', 'bridge', 's1', env={'MDTRAILER_LOCK_WAIT': '0.2'}, fails='-')
        assert f'ws task: {subtask}: another writer has held the lock of {subtask.parent} for 0.2 s; nothing was ' \
               'written, run the command again' in err
        assert subtask.read_text() == before

    def it_keeps_a_note_written_between_its_last_check_and_its_rename(ws, root, monkeypatch):
        started(ws)
        subtask = folder_of(root) / 'subtasks' / 's1.trailer.md'
        ws('subtask', 'approve', 'bridge', 's1')
        document, _ = store.split(subtask.read_text())
        subtask.write_text(document.rstrip('\n') + '\n\n<!-- trailer v1\n# notes\n-->\n')
        replace, writers = os.replace, []

        def note_then_replace(source, target):   # mdnotes writing its note right before ws task's rename
            if threading.current_thread() is threading.main_thread() and target == subtask and not writers:
                writers.append(threading.Thread(target=write_notes, args=(subtask, 1)))
                writers[0].start()
                writers[0].join(0.5)   # it writes now, unless the trailer lock makes it wait for this write
            return replace(source, target)
        monkeypatch.setattr(os, 'replace', note_then_replace)
        ws('subtask', 'test', 'bridge', 's1', 'make test')
        assert writers
        writers[0].join(10)
        text = subtask.read_text()
        assert 'note 0' in text, 'the note written before the rename is lost'
        assert 'make test' in text

    def it_locks_the_folder_of_a_linked_file_at_its_real_place(ws, root, tmp_path):
        started(ws)
        subtask = folder_of(root) / 'subtasks' / 's1.trailer.md'
        elsewhere = tmp_path / 'elsewhere'
        elsewhere.mkdir()
        real = elsewhere / 's1.trailer.md'
        real.write_text(subtask.read_text())
        subtask.unlink()
        subtask.symlink_to(real)
        with held(real):
            err = ws('subtask', 'approve', 'bridge', 's1', env={'MDTRAILER_LOCK_WAIT': '0.2'}, fails='-')
        assert f'another writer has held the lock of {subtask.parent} for 0.2 s' in err
        assert subtask.is_symlink() and 'status: proposed' in real.read_text()

    def it_writes_without_the_lock_on_a_filesystem_that_takes_none(ws, root, monkeypatch, capsys):
        started(ws)
        flock = fcntl.flock

        def no_folder_locks(fd, operation):   # the task lock (a file) still works; the folder refuses
            if os.path.isdir(f'/proc/self/fd/{fd}'):
                raise OSError(errno.EOPNOTSUPP, 'not supported')
            return flock(fd, operation)
        monkeypatch.setattr(store.fcntl, 'flock', no_folder_locks)
        monkeypatch.setattr(store, '_warned', set())
        ws('subtask', 'approve', 'bridge', 's1')
        assert 'status: active' in (folder_of(root) / 'subtasks' / 's1.trailer.md').read_text()


def describe_split():
    def it_leaves_a_file_without_a_trailer_as_it_is():
        assert store.split('---\na: 1\n---\nbody\n') == ('---\na: 1\n---\nbody\n', '')

    def it_leaves_a_quoted_marker_in_the_document():
        text = '# x\n\n<!-- trailer v1 is a line -->\n\nbody\n'
        assert store.split(text) == (text, '')
        quoted = '# x\n\n```\n<!-- trailer v1\n# notes\n```\n\nbody\n'
        assert store.split(quoted) == (quoted, '')

    def it_reads_the_whole_body_of_a_plain_file_quoting_the_marker(tmp_path):
        path = tmp_path / 'i1.md'
        path.write_text('---\nkind: inbox\n---\n# x\n\n<!-- trailer v1 is a line -->\n\nbody\n')
        assert store.read(path)[1].endswith('\n\nbody\n')

    def it_takes_the_last_trailer_block_to_the_end():
        doc, trailer = store.split('# x\n\n<!-- trailer v1 is a line of the text -->\n\nbody\n\n' + NOTES)
        assert doc.endswith('\n\nbody\n') and trailer == NOTES
