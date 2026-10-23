"""ws.config: git's config format, read and written without git."""
import pytest

from ws.config import ConfigError, ConfigFile, canonical, parse, quote, split_name, to_bool


def read(tmp_path, text):
    path = tmp_path / 'config'
    path.write_text(text)
    return ConfigFile(path)


def describe_names():
    def it_splits_section_subsection_and_key():
        assert split_name('role.plan.path') == ('role', 'plan', 'path')
        assert split_name('ws.search') == ('ws', None, 'search')

    def it_keeps_dots_inside_a_subsection():
        assert split_name('workspace.robots.sim.path') == ('workspace', 'robots.sim', 'path')

    def it_lowers_the_section_and_the_key_but_not_the_subsection():
        assert canonical('Role.Plan.PATH') == 'role.Plan.path'

    def it_refuses_a_key_without_a_section():
        with pytest.raises(ConfigError, match='does not contain a section'):
            split_name('name')


def describe_reading():
    def it_reads_sections_subsections_and_keys_in_order(tmp_path):
        config = read(tmp_path, '[workspace]\n\tname = robots-sim\n[role "plan"]\n\tpath = plans/<name>/\n')
        assert config.items() == [('workspace.name', 'robots-sim'), ('role.plan.path', 'plans/<name>/')]

    def it_matches_names_without_case(tmp_path):
        assert read(tmp_path, '[Workspace]\n\tNAME = x\n').get('workspace.name') == 'x'

    def it_reads_quotes_escapes_and_comments(tmp_path):
        config = read(tmp_path, '[a]\n\tb = " two  spaces " ; a comment\n\tc = x\\ty # another\n\td = "a;b"\n')
        assert config.get('a.b') == ' two  spaces '
        assert config.get('a.c') == 'x\ty'
        assert config.get('a.d') == 'a;b'

    def it_keeps_inner_spaces_and_drops_trailing_ones(tmp_path):
        assert read(tmp_path, '[a]\n\tb =  one two   \n').get('a.b') == 'one two'

    def it_follows_a_line_continuation(tmp_path):
        assert read(tmp_path, '[a]\n\tb = one \\\ntwo\n\tc = 3\n').items() == [('a.b', 'one two'), ('a.c', '3')]

    def it_gives_every_value_of_a_key_given_several_times(tmp_path):
        config = read(tmp_path, '[ws]\n\tsearch = ~/a/*/\n\tsearch = ~/b/*/\n')
        assert config.get_all('ws.search') == ['~/a/*/', '~/b/*/']
        assert config.get('ws.search') == '~/b/*/'

    def it_reads_a_bare_key_as_true(tmp_path):
        config = read(tmp_path, '[workspace]\n\tisolated\n')
        assert config.get_bool('workspace.isolated') is True

    def it_reads_the_old_dotted_section_form_in_lower_case(tmp_path):
        assert read(tmp_path, '[Role.Plan]\n\tpath = x\n').items() == [('role.plan.path', 'x')]

    def it_lists_a_sections_subsections_once_each(tmp_path):
        config = read(tmp_path, '[workspace "a"]\n\tpath = a\n[workspace]\n\tname = i\n[workspace "a"]\n\turl = u\n'
                                '[workspace "b"]\n\tpath = b\n')
        assert config.subsections('workspace') == ['a', 'b']

    def it_reads_a_missing_file_as_empty(tmp_path):
        config = ConfigFile(tmp_path / 'none')
        assert config.items() == [] and not config.exists

    def it_turns_whitespace_outside_quotes_into_spaces_once_the_value_has_started(tmp_path):
        config = read(tmp_path, '[a]\n\tb = x\ty\n\tc = "" x\n\td = "\tq"\n')
        assert config.items() == [('a.b', 'x y'), ('a.c', 'x'), ('a.d', '\tq')]

    def it_reads_a_key_on_the_line_of_its_section_header(tmp_path):
        assert read(tmp_path, '[a] b = 1 ; why\n\tc = 2\n').items() == [('a.b', '1'), ('a.c', '2')]

    def it_refuses_the_headers_git_refuses(tmp_path):
        for text in ('[ a ]\n', '[a ]\n', '[a "x" ]\n'):
            with pytest.raises(ConfigError, match='bad section header'):
                read(tmp_path, text)

    def it_reads_an_include_as_a_plain_section_and_never_follows_it(tmp_path):
        (tmp_path / 'other').write_text('[x]\n\ty = 1\n')
        config = read(tmp_path, '[a]\n[include]\n\tpath = other\n[includeIf "gitdir:~/w/"]\n\tpath = other\n')
        assert config.items() == [('include.path', 'other'), ('includeif.gitdir:~/w/.path', 'other')]

    def it_refuses_a_key_outside_any_section(tmp_path):
        with pytest.raises(ConfigError, match='bad config line 1'):
            read(tmp_path, 'name = x\n')

    def it_refuses_an_unterminated_quote(tmp_path):
        with pytest.raises(ConfigError, match='unterminated quote'):
            read(tmp_path, '[a]\n\tb = "open\n')

    def it_reads_a_broken_file_as_empty_when_not_strict_and_refuses_to_write_it(tmp_path):
        path = tmp_path / 'config'
        path.write_text('[a\n\tb = 1\n')
        config = ConfigFile(path, strict=False)
        assert config.items() == [] and 'bad section header' in str(config.error)
        with pytest.raises(ConfigError, match='bad section header'):
            config.set('a.b', '1')
        assert path.read_text() == '[a\n\tb = 1\n'

    def it_reads_an_unreadable_file_as_empty_when_not_strict(tmp_path):
        path = tmp_path / 'config'
        path.write_text('[a]\n\tb = 1\n')
        path.chmod(0)
        try:
            assert 'cannot read' in str(ConfigFile(path, strict=False).error)
            with pytest.raises(ConfigError, match='cannot read'):
                ConfigFile(path)
        finally:
            path.chmod(0o644)


def describe_booleans():
    @pytest.mark.parametrize('text, expected', [('true', True), ('Yes', True), ('on', True), ('1', True),
                                                ('false', False), ('no', False), ('off', False), ('0', False)])
    def it_reads_gits_words(text, expected):
        assert to_bool(text) is expected

    def it_refuses_anything_else():
        with pytest.raises(ValueError):
            to_bool('maybe')


def describe_writing():
    def it_replaces_only_the_line_of_the_key_it_sets(tmp_path):
        config = read(tmp_path, '# kept\n[workspace]\n\tname = old ; why\n\n\tkind = packages\n')
        config.set('workspace.name', 'new')
        assert config.path.read_text() == '# kept\n[workspace]\n\tname = new\n\n\tkind = packages\n'

    def it_adds_a_key_at_the_end_of_its_section(tmp_path):
        config = read(tmp_path, '[workspace]\n\tname = x\n[other]\n\tk = v\n')
        config.set('workspace.group', 'robots')
        assert config.path.read_text() == '[workspace]\n\tname = x\n\tgroup = robots\n[other]\n\tk = v\n'

    def it_adds_a_section_when_there_is_none(tmp_path):
        config = read(tmp_path, '[workspace]\n\tname = x')
        config.add('role.plan.path', 'plans/')
        assert config.path.read_text() == '[workspace]\n\tname = x\n[role "plan"]\n\tpath = plans/\n'

    def it_creates_the_file_and_its_folder(tmp_path):
        config = ConfigFile(tmp_path / 'deep' / 'config')
        config.add('ws.search', '~/a/*/')
        assert config.path.read_text() == '[ws]\n\tsearch = ~/a/*/\n'

    def it_refuses_to_set_a_key_with_several_values(tmp_path):
        config = read(tmp_path, '[ws]\n\tsearch = a\n\tsearch = b\n')
        with pytest.raises(ConfigError, match='multiple values') as error:
            config.set('ws.search', 'c')
        assert error.value.code == 5

    def it_unsets_one_value_or_every_value(tmp_path):
        config = read(tmp_path, '[ws]\n\tsearch = a\n\tsearch = b\n\tsearch = ab\n')
        config.unset('ws.search', '^b$')
        assert config.get_all('ws.search') == ['a', 'ab']
        assert config.unset('ws.search', 'a', every=True) == 2
        assert config.path.read_text() == ''  # the section left empty goes, as git does

    def it_ends_the_last_line_before_adding_to_a_file_without_a_final_newline(tmp_path):
        config = read(tmp_path, '[a]\n\tb = 1')
        config.add('a.c', '2')
        assert config.path.read_text() == '[a]\n\tb = 1\n\tc = 2\n'
        config = read(tmp_path, '[a]')
        config.set('a.c', '2')
        assert config.path.read_text() == '[a]\n\tc = 2\n'

    def it_writes_through_a_link_and_keeps_the_link(tmp_path):
        (tmp_path / 'real').write_text('[a]\n\tb = 1\n')
        (tmp_path / 'config').symlink_to('real')
        ConfigFile(tmp_path / 'config').set('a.b', '2')
        assert (tmp_path / 'config').is_symlink()
        assert (tmp_path / 'real').read_text() == '[a]\n\tb = 2\n'

    def it_writes_a_new_key_with_the_case_given(tmp_path):
        config = read(tmp_path, '[a]\n')
        config.set('a.FooBar', 'x')
        assert config.path.read_text() == '[a]\n\tFooBar = x\n'

    def it_keeps_the_header_when_setting_or_unsetting_a_key_on_its_line(tmp_path):
        config = read(tmp_path, '[a] b = 1\n\tc = 2\n')
        config.set('a.b', '3')
        assert config.path.read_text() == '[a]\n\tb = 3\n\tc = 2\n'
        config = read(tmp_path, '[a] b = 1\n\tc = 2\n')
        config.unset('a.b')
        assert config.path.read_text() == '[a]\n\tc = 2\n'

    def it_keeps_a_section_left_empty_that_holds_a_comment(tmp_path):
        config = read(tmp_path, '[a]\n\t# why\n\tb = 1\n[c]\n\td = 2\n')
        config.unset('a.b')
        assert config.path.read_text() == '[a]\n\t# why\n[c]\n\td = 2\n'

    def it_says_when_there_is_nothing_to_unset(tmp_path):
        with pytest.raises(ConfigError) as error:
            read(tmp_path, '[ws]\n').unset('ws.search')
        assert error.value.code == 5

    def it_quotes_a_value_that_would_not_read_back():
        assert quote(' padded') == '" padded"'
        assert quote('a;b') == '"a;b"'
        assert quote('plain value') == 'plain value'

    def it_writes_values_that_read_back_the_same(tmp_path):
        config = read(tmp_path, '')
        for value in (' lead', 'trail ', 'a#b', 'quote"s', 'back\\slash', 'tab\tin'):
            config.add('a.b', value)
        assert ConfigFile(config.path).get_all('a.b') == [' lead', 'trail ', 'a#b', 'quote"s', 'back\\slash',
                                                          'tab\tin']


def describe_parse():
    def it_keeps_every_line_of_the_file():
        lines, sections = parse('[a]\n\tb = 1\n; end\n')
        assert ''.join(lines) == '[a]\n\tb = 1\n; end\n'
        assert [section.prefix for section in sections] == ['a']
