"""ws.commands.status: one repository's state, and its lines."""
import subprocess

from ws.commands import status

GIT = ['git', '-c', 'user.name=ci', '-c', 'user.email=ci@example.com']


def describe_repository():
    def it_is_no_repository_inside_another_ones_tree(tmp_path):
        subprocess.run(['git', 'init', '-q', '-b', 'main', str(tmp_path)], check=True)
        (tmp_path / 'inner').mkdir()
        found = status.repository('inner', str(tmp_path / 'inner'))
        assert found.not_repository and found.dirty

    def it_counts_the_changed_and_untracked_files(tmp_path):
        subprocess.run(['git', 'init', '-q', '-b', 'main', str(tmp_path)], check=True)
        (tmp_path / 'a').write_text('a')
        subprocess.run([*GIT, '-C', str(tmp_path), 'add', 'a'], check=True)
        (tmp_path / 'b').write_text('b')
        found = status.repository('x', str(tmp_path))
        assert found.branch == 'main' and found.state == ['1 changed, 1 not tracked', 'no commit yet']
        assert found.changes == ['A  a', '?? b']

    def it_is_clean_with_nothing_to_say(tmp_path):
        found = status.Repository('x', '/x', branch='main')
        assert not found.dirty and found.lines('/h', short=False) == ['x              main: clean']


def describe_lines():
    def it_shows_forty_files_at_most_and_none_when_short():
        found = status.Repository('x', '/x', branch='main', state=['50 changed, 0 not tracked'],
                                  changes=[f' M f{i}' for i in range(50)])
        assert len(found.lines('/h', short=False)) == 41
        assert found.lines('/h', short=True) == ['x              main: 50 changed, 0 not tracked']

    def it_writes_the_home_folder_as_a_tilde():
        assert status.tilde('/h/ws/a', '/h') == '~/ws/a' and status.tilde('/x/a', '/h') == '/x/a'
