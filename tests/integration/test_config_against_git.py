"""ws.config against git itself: the same files read the same way, the same writes leave the same keys.

The only specs that need git: they keep the parser from drifting from the format it reads.
"""
import shutil
import subprocess

import pytest

from ws.config import ConfigFile

pytestmark = pytest.mark.skipif(shutil.which('git') is None, reason='needs git')

SAMPLES = {
    'workspace': '[workspace]\n\tname = robots-sim\n\tkind = autoproj\n\tgroup = robots\n',
    'instance': '[workspace]\n\tname = hub-1\n\tkind = instance\n[workspace "robots-sim"]\n\tpath = robots/robots-sim\n'
                '\turl = https://example.com/ws-robots-sim.git\n[role "plan"]\n\tpath = plans/<package>/<name>/\n'
                '\tshape = folder\n\ttrack = true\n[lookup]\n\tscope = document\n',
    'comments': '# a comment\n; another\n[a]\n\tb = 1 ; trailing\n\tc = two words # trailing\n\n[d]\n\te = 3\n',
    'quotes': '[a]\n\tb = " lead and trail "\n\tc = "semi;colon" and more\n\td = esc\\"aped\\\\\n\te = tab\\there\n',
    'continuation': '[a]\n\tb = one \\\n  two\n\tc = 3\n',
    'case': '[Section]\n\tKey = v\n[Section "Sub Name"]\n\tOther-Key = w\n',
    'repeated': '[ws]\n\tsearch = ~/ws/*/\n\tsearch = ~/other/*/\n',
    'bare': '[workspace]\n\tisolated\n\tname = x\n',
    'dotted': '[role.Plan]\n\tpath = x\n',
    'empty-value': '[a]\n\tb =\n\tc = ""\n',
    'subsection-escapes': '[a "with \\"quote\\" and \\\\"]\n\tb = 1\n',
    'no-final-newline': '[a]\n\tb = 1',
    'whitespace': '[a]\n\tb = x\ty  z\n\tc = "" x\n\td = "\tq" r\n',
    'include': '[a]\n\tb = 1\n[include]\n\tpath = other\n[includeIf "gitdir:~/w/"]\n\tpath = other\n',
    'key-on-header-line': '[a] b = 1\n\tc = 2\n[d "e"] f = 3 ; why\n',
}


def git_list(path):
    out = subprocess.run(['git', 'config', '-f', str(path), '--list', '-z'], capture_output=True, check=True).stdout
    items = []
    for record in out.decode().split('\0')[:-1]:
        name, newline, value = record.partition('\n')
        items.append((name, value if newline else None))
    return items


def describe_reading():
    @pytest.mark.parametrize('name', sorted(SAMPLES))
    def it_reads_each_sample_as_git_does(tmp_path, name):
        path = tmp_path / 'config'
        path.write_text(SAMPLES[name])
        assert ConfigFile(path).items() == git_list(path)


WRITES = [
    ('set', ['workspace.name', 'renamed']),
    ('set', ['workspace.group', 'robots']),
    ('add', ['ws.search', '~/third/*/']),
    ('set', ['role.plan.track', 'false']),
    ('set', ['role.report.path', 'experiments/<package>/<name>/']),
    ('set', ['a.b', ' needs quotes; really ']),
    ('unset', ['workspace.kind']),
]


# Each write against git's, byte for byte: what the write leaves around the key matters as much as the key.
BYTES = [
    ('[a]\n\tb = 1', 'add', ['a.c', '2']),
    ('[a]', 'set', ['a.c', '2']),
    ('[a]\n', 'set', ['a.FooBar', 'x']),
    ('[a]\n\tb = 1\n[c]\n\td = 2\n', 'unset', ['a.b']),
    ('[a]\n\t# why\n\tb = 1\n[c]\n\td = 2\n', 'unset', ['a.b']),
    ('[a] b = 1\n\tc = 2\n', 'set', ['a.b', '3']),
    ('[a] b = 1\n\tc = 2\n', 'unset', ['a.b']),
    ('# kept\n[workspace]\n\tname = old ; why\n\n\tkind = packages\n', 'set', ['workspace.name', 'new']),
]


def describe_writing():
    @pytest.mark.parametrize('action, args', WRITES)
    def it_leaves_the_same_keys_as_git_after_a_write(tmp_path, action, args):
        ours, theirs = tmp_path / 'ours', tmp_path / 'theirs'
        for path in (ours, theirs):
            path.write_text(SAMPLES['instance'] + SAMPLES['repeated'])
        config = ConfigFile(ours)
        getattr(config, action)(*args)
        git_args = {'set': [], 'add': ['--add'], 'unset': ['--unset']}[action]
        subprocess.run(['git', 'config', '-f', str(theirs), *git_args, *args], check=True)
        assert git_list(ours) == git_list(theirs)

    @pytest.mark.parametrize('text, action, args', BYTES)
    def it_writes_the_same_bytes_as_git(tmp_path, text, action, args):
        ours, theirs = tmp_path / 'ours', tmp_path / 'theirs'
        for path in (ours, theirs):
            path.write_text(text)
        getattr(ConfigFile(ours), action)(*args)
        git_args = {'set': [], 'add': ['--add'], 'unset': ['--unset']}[action]
        subprocess.run(['git', 'config', '-f', str(theirs), *git_args, *args], check=True)
        assert ours.read_text() == theirs.read_text()

    def it_writes_through_a_link_as_git_does(tmp_path):
        for side in ('ours', 'theirs'):
            (tmp_path / f'{side}-real').write_text('[a]\n\tb = 1\n')
            (tmp_path / side).symlink_to(f'{side}-real')
        ConfigFile(tmp_path / 'ours').set('a.b', '2')
        subprocess.run(['git', 'config', '-f', str(tmp_path / 'theirs'), 'a.b', '2'], check=True)
        assert (tmp_path / 'ours').is_symlink() and (tmp_path / 'theirs').is_symlink()
        assert (tmp_path / 'ours-real').read_text() == (tmp_path / 'theirs-real').read_text()
