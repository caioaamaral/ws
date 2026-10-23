"""ws.documents.markdown: the files searched, the links in a text, the trailer kept apart."""
from conftest import make_workspace
from ws.documents.markdown import map_links, resolve, split_trailer, walk, write_target


def targets(text):
    found = []
    map_links(text, lambda target: found.append(target))
    return found


def describe_map_links():
    def it_finds_inline_links_reference_definitions_and_html_sources():
        text = 'see [a](a.md) and [b](<b c.md>)\n[ref]: r.md "title"\n<img src="i.png"> <a href="h.md">h</a>\n'
        assert targets(text) == ['a.md', 'b', 'r.md', 'i.png', 'h.md']

    def it_leaves_code_blocks_and_inline_code_alone():
        text = '```\n[x](x.md)\n```\n`[y](y.md)` and [z](z.md)\n~~~\n[w](w.md)\n~~~\n'
        assert targets(text) == ['z.md']

    def it_applies_fix_and_keeps_a_target_fix_returns_none_for():
        text = '[a](a.md) [b](b.md)\n'
        assert map_links(text, lambda t: 'new.md' if t == 'a.md' else None) == '[a](new.md) [b](b.md)\n'


def describe_split_trailer():
    def it_keeps_the_trailer_byte_for_byte():
        text = '# Doc\n\nbody\n\n<!-- trailer v1\n# history\n[x](x.md)\n-->\n'
        assert split_trailer(text) == ('# Doc\n\nbody\n', '\n<!-- trailer v1\n# history\n[x](x.md)\n-->\n')

    def it_finds_no_trailer_in_a_plain_document():
        assert split_trailer('# Doc\n<!-- a comment -->\n') == ('# Doc\n<!-- a comment -->\n', '')


def describe_targets():
    def it_resolves_the_three_styles_and_keeps_the_anchor(tmp_path):
        home = tmp_path / 'home'
        assert resolve('../b.md#part', tmp_path / 'a', home) == (tmp_path / 'b.md', '#part', 'relative')
        assert resolve('~/x/y.md', tmp_path, home) == (home / 'x' / 'y.md', '', 'home')
        assert resolve('/etc/hosts', tmp_path, home)[2] == 'absolute'

    def it_skips_urls_and_anchors_alone(tmp_path):
        for target in ('https://example.com/a.md', 'mailto:x@example.com', '#heading', ''):
            assert resolve(target, tmp_path, tmp_path) is None

    def it_writes_a_target_back_in_its_style(tmp_path):
        home = tmp_path / 'home'
        real = home / 'ws' / 'plans' / 'p.md'
        assert write_target(real, '#a', 'relative', home / 'ws' / 'issues', False, home) == '../plans/p.md#a'
        assert write_target(real, '', 'home', tmp_path, False, home) == '~/ws/plans/p.md'
        assert write_target(home / 'ws' / 'plans', '', 'relative', home / 'ws', True, home) == 'plans/'


def describe_walk():
    def it_searches_the_instance_and_the_workspaces_but_not_packages_or_scratchpads(instance):
        for path in ('plans/p.md', 'src/pkg/README.md', 'scratchpads/s.md', '.git/x.md', 'notes.txt'):
            (instance.renderer / path).parent.mkdir(parents=True, exist_ok=True)
            (instance.renderer / path).write_text('[p](plans/p.md)\n')
        (instance.ws / 'README.md').write_text('# hub\n')
        found = walk(instance.context())
        assert instance.renderer / 'plans' / 'p.md' in found and instance.ws / 'README.md' in found
        assert not [path for path in found if 'src' in path.parts or 'scratchpads' in path.parts or '.git' in path.parts]

    def it_finds_only_the_files_that_name_a_word_when_asked(instance):
        (instance.renderer / 'a.md').write_text('links to grip\n')
        (instance.renderer / 'b.md').write_text('nothing\n')
        assert walk(instance.context(), {'grip'}) == [instance.renderer / 'a.md']

    def it_searches_a_workspace_outside_the_instance(tmp_path, instance):
        outside = make_workspace(tmp_path / 'elsewhere' / 'solo', 'solo')
        (outside / 'n.md').write_text('# n\n')
        config = instance.home / '.config' / 'ws' / 'config'
        config.parent.mkdir(parents=True)
        config.write_text(f'[ws]\n\tsearch = {instance.ws}/*/\n\tsearch = {tmp_path}/elsewhere/*/\n')
        assert outside / 'n.md' in walk(instance.context())
