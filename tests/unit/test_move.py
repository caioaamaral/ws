"""ws.documents.move: the links rewritten for a move, and the plan's refusals."""
import pytest

from ws.documents import DocumentError
from ws.documents.move import apply, moved, plan, rewrite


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
        apply(moving)
        assert (instance.renderer / 'README.md').read_text() == '[plan](archived/plans/p.md)\n'
        assert (instance.robots_sim / 'notes.md').read_text() == '[theirs](../../renderer/archived/plans/p.md)\n'
        assert (instance.renderer / 'archived' / 'plans' / 'p.md').read_text() == '[back](../../README.md)\n'
        assert not (instance.renderer / 'plans' / 'p.md').exists()
