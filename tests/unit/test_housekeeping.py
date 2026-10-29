"""ws.commands.housekeeping's steps on their own (the whole command: tests/integration/test_housekeeping_recorded.py)."""
import json
import os

from ws.commands import housekeeping


def describe_draft_branch():
    def it_reads_the_frontmatter(tmp_path):
        draft = tmp_path / 'feat.md'
        draft.write_text('---\ntitle: x\nbranch:   feat-y\n---\n# Feat\n')
        assert housekeeping.draft_branch(draft) == 'feat-y'

    def it_reads_none_outside_a_block_between_two_dashes_lines(tmp_path):
        draft = tmp_path / 'feat.md'
        draft.write_text('# Feat\nbranch: no\n')
        assert housekeeping.draft_branch(draft) == ''

    def it_reads_a_later_block_as_sed_does(tmp_path):
        draft = tmp_path / 'feat.md'
        draft.write_text('---\ntitle: x\n---\ntext\n---\nbranch: later\n---\n')
        assert housekeeping.draft_branch(draft) == 'later'


def describe_unindexed():
    def it_lists_the_files_no_index_links_one_folder_down(tmp_path):
        (tmp_path / 'issues' / 'pkg' / 'deeper').mkdir(parents=True)
        (tmp_path / 'issues' / 'README.md').write_text('[a](pkg/0001-a.md)\n')
        for name in ('pkg/0001-a.md', 'pkg/0002-b.md', 'pkg/deeper/c.md'):
            (tmp_path / 'issues' / name).write_text('# x\n')
        assert housekeeping.unindexed(tmp_path) == [
            "issues/pkg/0002-b.md: in no index (issues/README.md or its folder's README.md)"]

    def it_says_a_kind_with_files_and_no_index(tmp_path):
        (tmp_path / 'docs' / 'adr').mkdir(parents=True)
        (tmp_path / 'docs' / 'adr' / '0001-x.md').write_text('# x\n')
        assert housekeeping.unindexed(tmp_path) == ['docs/adr/: 1 file(s) and no README.md index']


def describe_excludes():
    def it_adds_the_instance_and_keeps_the_users_entries(tmp_path):
        path = tmp_path / '.claude' / 'settings.local.json'
        path.parent.mkdir()
        path.write_text('{"claudeMdExcludes": ["/mine"]}')
        assert housekeeping.excludes(path, '/home/ws', True, check=True) == (
            'problem', 'isolated, but the instance still loads')
        assert housekeeping.excludes(path, '/home/ws', True, check=False)[0] == 'fixed'
        assert json.loads(path.read_text()) == {
            'claudeMdExcludes': ['/mine', '/home/ws/CLAUDE.md', '/home/ws/.claude/rules/**']}
        assert housekeeping.excludes(path, '/home/ws', True, check=True) == ('ok', 'isolated, the instance left out')

    def it_reports_a_file_that_is_no_object(tmp_path):
        path = tmp_path / 'settings.local.json'
        path.write_text('[]')
        assert housekeeping.excludes(path, '/home/ws', False, check=False)[0] == 'problem'

    def it_reports_entries_that_are_no_list(tmp_path):
        path = tmp_path / 'settings.local.json'
        path.write_text('{"claudeMdExcludes": null}')
        assert housekeeping.excludes(path, '/home/ws', True, check=False) == (
            'problem', '.claude/settings.local.json unreadable (claudeMdExcludes is not a list)')


def describe_newer():
    def it_finds_the_buildconf_files_two_levels_down_only(tmp_path):
        for rel in ('manifest', 'a.yml', 'notes.txt', 'sub/b.rb', 'sub/deeper/c.yml'):
            (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / rel).write_text('')
        os.utime(tmp_path / 'a.yml', (0, 0))
        found = sorted(str(p.relative_to(tmp_path)) for p in housekeeping._newer(tmp_path, 10 ** 9))
        assert found == ['manifest', 'sub/b.rb']
