"""ws.documents.move: the links rewritten for a move, the plan's refusals, and the rows in mdquill's table."""
import json
import subprocess

import pytest

from ws.documents import DocumentError
from ws.documents.move import apply, moved, plan, rewrite

# A table as mdquill keeps it, in a JSON file: path -> [kind, scope]. retrack refuses a file with no row, and one
# that leaves its scope's workspace, naming the mark to run there.
FAKE_MDQUILL = '''#!/usr/bin/env python3
import json, os, sys
store = os.environ['FAKE_ROWS']
rows = json.load(open(store))
command, args = sys.argv[1], sys.argv[2:]
if command == 'retrack':
    old, new = args
    if old not in rows:
        sys.exit(print(f"mdquill: {old} has no row in its scopes' tables", file=sys.stderr) or 1)
    kind, scope = rows[old]
    if not new.startswith(os.path.dirname(os.path.dirname(scope)) + '/'):
        sys.exit(print(f"mdquill: {new} is outside {scope}'s folder: `mdquill drop {old}`, then "
                       f"`mdquill mark {new} {kind}` in its new scope", file=sys.stderr) or 1)
    rows[new] = rows.pop(old)
elif command == 'mark':
    assert args[2] == '--config-dir' and os.path.isdir(args[3])
    rows[args[0]] = [args[1], args[3]]
elif command == 'drop':
    del rows[args[0]]
json.dump(rows, open(store, 'w'))
'''


class Rows:
    """The fake mdquill and the table it keeps: `env` for a context that finds it, `table` to set or read the rows."""

    def __init__(self, tmp_path):
        folder, self.store = tmp_path / 'tools', tmp_path / 'rows.json'
        folder.mkdir()
        (folder / 'mdquill').write_text(FAKE_MDQUILL)
        (folder / 'mdquill').chmod(0o755)
        self.store.write_text('{}')
        self.env = {'PATH': f'{folder}:/usr/bin:/bin', 'FAKE_ROWS': str(self.store)}

    def table(self, add: dict | None = None) -> dict:
        if add:
            self.store.write_text(json.dumps({str(path): [kind, str(scope)] for path, (kind, scope) in add.items()}))
        return {path: tuple(row) for path, row in json.loads(self.store.read_text()).items()}


@pytest.fixture
def rows(tmp_path):
    return Rows(tmp_path)


def describe_moved():
    def it_follows_the_moved_path_and_what_is_inside_it(tmp_path):
        old, new = tmp_path / 'a', tmp_path / 'b'
        assert moved(old, old, new) == new
        assert moved(old / 'x' / 'y.md', old, new) == new / 'x' / 'y.md'
        assert moved(tmp_path / 'c.md', old, new) is None


def describe_rewrite():
    def it_points_a_link_at_the_new_place_keeping_its_anchor(tmp_path):
        (tmp_path / 'plans').mkdir()
        (tmp_path / 'plans' / 'p.md').write_text('')
        here = tmp_path / 'README.md'
        text = '[p](plans/p.md#goal) [q](plans/q.md)\n'
        assert rewrite(text, here, here, tmp_path / 'plans' / 'p.md', tmp_path / 'archived' / 'p.md', tmp_path) == \
            '[p](archived/p.md#goal) [q](plans/q.md)\n'

    def it_keeps_a_moved_files_own_relative_links_on_their_targets(tmp_path):
        (tmp_path / 'other.md').write_text('')
        here, there = tmp_path / 'a' / 'doc.md', tmp_path / 'b' / 'c' / 'doc.md'
        text = '[o](../other.md) [gone](../missing.md) [u](https://x.org)\n'
        assert rewrite(text, here, there, here, there, tmp_path) == \
            '[o](../../other.md) [gone](../missing.md) [u](https://x.org)\n'

    def it_leaves_the_trailer_alone(tmp_path):
        old = tmp_path / 'p.md'
        old.write_text('')
        text = '[p](p.md)\n\n<!-- trailer v1\n[p](p.md)\n-->\n'
        here = tmp_path / 'r.md'
        assert rewrite(text, here, here, old, tmp_path / 'q.md', tmp_path) == \
            '[p](q.md)\n\n<!-- trailer v1\n[p](p.md)\n-->\n'


def describe_plan():
    def it_refuses_what_is_missing_taken_or_inside_itself(instance):
        context = instance.context()
        folder = instance.renderer / 'plans'
        folder.mkdir()
        (folder / 'p.md').write_text('')
        (instance.renderer / 'q.md').write_text('')
        with pytest.raises(DocumentError, match='no such file'):
            plan(context, str(instance.renderer / 'nope.md'), str(instance.renderer / 'x.md'))
        with pytest.raises(DocumentError, match='already exists'):
            plan(context, str(folder / 'p.md'), str(instance.renderer / 'q.md'))
        with pytest.raises(DocumentError, match='inside'):
            plan(context, str(folder), str(folder / 'deeper' / 'plans'))

    def it_puts_a_document_inside_a_folder_given_with_a_slash(instance):
        (instance.renderer / 'p.md').write_text('')
        moving = plan(instance.context(), str(instance.renderer / 'p.md'), str(instance.renderer / 'archived') + '/')
        assert moving.new == instance.renderer / 'archived' / 'p.md' and not moving.init

    def it_refuses_a_move_to_a_trackable_name_without_mdtrack(instance, monkeypatch):
        (instance.renderer / 'p.md').write_text('')
        monkeypatch.setenv('PATH', '/nowhere')
        with pytest.raises(DocumentError, match='mdtrack is not installed'):
            plan(instance.context(PATH='/nowhere'), str(instance.renderer / 'p.md'),
                 str(instance.renderer / 'p.trailer.md'))

    def it_moves_and_rewrites_every_link_across_the_workspaces(instance):
        (instance.renderer / 'plans').mkdir()
        (instance.renderer / 'plans' / 'p.md').write_text('[back](../README.md)\n')
        (instance.renderer / 'README.md').write_text('[plan](plans/p.md)\n')
        (instance.robots_sim / 'notes.md').write_text('[theirs](../../renderer/plans/p.md)\n')
        moving = plan(instance.context(), str(instance.renderer / 'plans' / 'p.md'),
                      str(instance.renderer / 'archived' / 'plans' / 'p.md'))
        assert moving.others == [instance.renderer / 'README.md', instance.robots_sim / 'notes.md']
        assert apply(instance.context(), moving) == []
        assert (instance.renderer / 'README.md').read_text() == '[plan](archived/plans/p.md)\n'
        assert (instance.robots_sim / 'notes.md').read_text() == '[theirs](../../renderer/archived/plans/p.md)\n'
        assert (instance.renderer / 'archived' / 'plans' / 'p.md').read_text() == '[back](../../README.md)\n'
        assert not (instance.renderer / 'plans' / 'p.md').exists()


def describe_the_rows():
    def it_takes_each_row_along_and_leaves_a_file_with_none(instance, rows):
        scope = instance.renderer / '.ws' / 'mdquill'
        (instance.renderer / 'plans').mkdir()
        for name in ('p.md', 'q.md'):
            (instance.renderer / 'plans' / name).write_text('')
        rows.table({instance.renderer / 'plans' / 'p.md': ('plan', scope)})
        context = instance.context(**rows.env)
        moving = plan(context, str(instance.renderer / 'plans'), str(instance.renderer / 'archived') + '/')
        assert apply(context, moving) == []
        assert rows.table() == {str(instance.renderer / 'archived' / 'plans' / 'p.md'): ('plan', str(scope))}

    def it_moves_a_row_into_the_new_workspaces_table(instance, rows):
        (instance.renderer / 'p.md').write_text('')
        rows.table({instance.renderer / 'p.md': ('plan', instance.renderer / '.ws' / 'mdquill')})
        context = instance.context(**rows.env)
        assert apply(context, plan(context, str(instance.renderer / 'p.md'), str(instance.robots_sim / 'p.md'))) == []
        there = instance.robots_sim / '.ws' / 'mdquill'
        assert there.is_dir() and rows.table() == {str(instance.robots_sim / 'p.md'): ('plan', str(there))}

    def it_says_what_mdquill_could_not_do(instance, rows, tmp_path):
        (instance.renderer / 'p.md').write_text('')
        rows.table({instance.renderer / 'p.md': ('plan', instance.renderer / '.ws' / 'mdquill')})
        outside = tmp_path / 'elsewhere'
        outside.mkdir()
        context = instance.context(**rows.env)
        problems = apply(context, plan(context, str(instance.renderer / 'p.md'), str(outside) + '/'))
        assert len(problems) == 1 and 'is outside' in problems[0]

    def it_moves_without_mdquill(instance):
        (instance.renderer / 'p.md').write_text('')
        context = instance.context()
        assert apply(context, plan(context, str(instance.renderer / 'p.md'), str(instance.renderer / 'q.md'))) == []

    def it_says_once_when_mdquill_is_too_old_for_the_table(instance, rows):
        (instance.renderer / 'plans').mkdir()
        for name in ('p.md', 'q.md'):
            (instance.renderer / 'plans' / name).write_text('')
        mdquill = rows.store.parent / 'tools' / 'mdquill'
        mdquill.write_text("#!/bin/sh\necho \"mdquill: error: argument command: invalid choice: 'retrack'\" >&2; exit 2\n")
        context = instance.context(**rows.env)
        moving = plan(context, str(instance.renderer / 'plans'), str(instance.renderer / 'archived') + '/')
        assert apply(context, moving) == [
            'mdquill is older than ws needs (it has no table of documents, or no --config-dir): update it']

    def it_names_the_document_whose_row_did_not_follow(instance, rows, tmp_path):
        (instance.renderer / 'p.md').write_text('')
        rows.table({instance.renderer / 'p.md': ('plan', instance.renderer / '.ws' / 'mdquill')})
        (tmp_path / 'elsewhere').mkdir()
        context = instance.context(**rows.env)
        problems = apply(context, plan(context, str(instance.renderer / 'p.md'), str(tmp_path / 'elsewhere') + '/'))
        assert len(problems) == 1 and problems[0].startswith(f"{context.shown(instance.renderer / 'p.md')}: its row")


FAKE_MDTRACK = '#!/bin/sh\n[ "$1" = init ] && git -C "$(dirname "$2")" mv -- "$2" "${2%.md}.trailer.md"\n'


def repository(root, ignore='archived/\n', names=('p.md', 'q.md', 'run.sh')):
    """root as a repository with plans/<names> committed and .gitignore holding ignore; returns its short status."""
    git = ['git', '-C', str(root), '-c', 'user.name=t', '-c', 'user.email=t@t']
    (root / '.gitignore').write_text(ignore)
    (root / 'plans').mkdir()
    for name in names:
        (root / 'plans' / name).write_text('')
    subprocess.run([*git, 'init', '-q'], check=True)
    subprocess.run([*git, 'add', '-A'], check=True)
    subprocess.run([*git, 'commit', '-qm', 'init'], check=True)
    return lambda: subprocess.run([*git, 'status', '--short'], capture_output=True, text=True).stdout


def moving(instance, old, new, **environ):
    context = instance.context(**environ)
    apply(context, plan(context, f'{instance.renderer}/{old}', f'{instance.renderer}/{new}'))


def describe_git():
    def it_moves_a_tracked_file_with_git_mv(instance):
        status = repository(instance.renderer)
        moving(instance, 'plans/p.md', 'r.md')
        assert status() == 'R  plans/p.md -> r.md\n'

    def it_takes_a_file_moved_into_an_ignored_place_out_of_the_index(instance):
        status = repository(instance.renderer)
        moving(instance, 'plans/p.md', 'archived/')
        assert (instance.renderer / 'archived' / 'p.md').is_file() and status() == 'D  plans/p.md\n'

    def it_takes_a_folder_moved_into_an_ignored_place_out_of_the_index(instance):
        status = repository(instance.renderer)
        moving(instance, 'plans', 'archived/')
        assert (instance.renderer / 'archived' / 'plans' / 'q.md').is_file()
        assert status() == 'D  plans/p.md\nD  plans/q.md\nD  plans/run.sh\n'

    def it_asks_git_about_a_new_folder_as_a_folder(instance):
        status = repository(instance.renderer, '/experiments/*\n!/experiments/*/\n')
        moving(instance, 'plans', 'experiments/arm')
        assert status().startswith('R  plans/p.md -> experiments/arm/p.md\n')

    def it_keeps_a_folder_renamed_to_an_ignored_name_out_of_the_index(instance):
        status = repository(instance.renderer, 'old/\n')
        moving(instance, 'plans', 'old')
        assert status() == 'D  plans/p.md\nD  plans/q.md\nD  plans/run.sh\n'

    def it_takes_out_only_the_files_ignored_where_they_land(instance):
        status = repository(instance.renderer, 'archived/**/*.sh\n')
        moving(instance, 'plans', 'archived/plans')
        assert status() == 'R  plans/p.md -> archived/plans/p.md\nR  plans/q.md -> archived/plans/q.md\n' \
                           'D  plans/run.sh\n'

    def it_asks_about_the_trackable_name_mdtrack_init_gives(instance, tmp_path):
        tools = tmp_path / 'tools'
        tools.mkdir()
        (tools / 'mdtrack').write_text(FAKE_MDTRACK)
        (tools / 'mdtrack').chmod(0o755)
        status = repository(instance.renderer, 'archived/*\n!archived/*.trailer.md\n')
        moving(instance, 'plans/p.md', 'archived/p.trailer.md', PATH=f'{tools}:/usr/bin:/bin')
        assert status() == 'R  plans/p.md -> archived/p.trailer.md\n'

    def it_reads_a_name_with_pattern_characters_as_itself(instance):
        status = repository(instance.renderer, names=('n[1].md', 'n1.md'))
        moving(instance, 'plans/n[1].md', 'archived/')
        assert status() == 'D  plans/n[1].md\n'  # plans/n1.md stays
