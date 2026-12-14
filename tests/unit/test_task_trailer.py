"""ws.task with trackable files: task.md, the subtasks and the inbox items made `<name>.trailer.md` by mdtrack, their
trailer kept byte for byte, a task written before still read, and the paths ws task show gives."""
import json
import os
import sys

import pytest

from ws.claude import registry, sessions
from ws.context import Context
from ws.task import cli, store

# A fake mdtrack: `init <file>` renames <name>.md to <name>.trailer.md and adds a trailer.
FAKE_MDTRACK = f'''#!{sys.executable}
import sys
from pathlib import Path
if sys.argv[1:2] != ['init']:
    sys.exit(2)
path = Path(sys.argv[2])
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
    """Runs `ws task <args> --json` with the fake mdtrack on PATH (`mdtrack=False`: without it): the JSON."""
    def run(*args, mdtrack=True):
        environ = {'HOME': str(root.parent.parent), 'WS_HOME': str(root.parent),
                   'PATH': str(tools) if mdtrack else str(tools.parent / 'none')}
        code = cli.main(Context.from_environ(environ, target=str(root)), [*args, '--json'])
        out, err = capsys.readouterr()
        assert code == 0, err
        return json.loads(out)
    return run


def folder_of(root):
    return root / 'tasks' / 'renderer' / 'bridge'


def started(ws, **given):
    ws('new', 'bridge', '--package', 'renderer', '--goal', 'Expose the lidar', '--accept', 'reaches', **given)
    ws('subtask', 'propose', 'bridge', '--title', 'adapter', '--why', 'the framework side', **given)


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
