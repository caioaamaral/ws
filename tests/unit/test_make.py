"""The pieces of `ws manifest`, `ws package` and `ws workspace`: copy_template's lines and order, the collation,
a section removed from a config file, the package search, the placeholders."""
import os
import subprocess

import pytest

from conftest import make_workspace, write_config
from ws.commands import manifest, package, workspace
from ws.config import ConfigError, ConfigFile
from ws.lib import collate
from ws.roles import Copied, copied_lines, copy_template
from ws.workspace import Workspace


def describe_copied_lines():
    def it_prints_each_entry_in_order_then_counts_the_files():
        copied = Copied()
        copied.create('a.md')
        copied.skip('b.md')
        copied.create('docs/')
        assert copied_lines(copied, dry=False) == ['   create a.md', '   skip   b.md (exists)', '   create docs/',
                                                   '   1 file(s) created, 1 skipped']

    def it_says_to_create_on_a_dry_run():
        assert copied_lines(Copied(), dry=True) == ['   0 file(s) to create, 0 skipped']


def describe_copy_template_order():
    def it_sorts_full_paths_as_strings_not_by_parts(tmp_path):
        template = tmp_path / 't'
        for rel in ('docs/adr/a.md', 'docs-x/b.md', 'Upper.md', '.hidden'):
            write_config(template / rel, 'x\n')
        copied = copy_template(template, tmp_path / 'd', 'packages', 'n', dry=True)
        assert [path for _, path in copied.entries] == ['.hidden', 'Upper.md', 'docs-x/b.md', 'docs/adr/a.md',
                                                        'docs/', 'docs-x/', 'docs/adr/']

    def it_follows_the_order_it_is_given(tmp_path):
        template = tmp_path / 't'
        for rel in ('B.md', 'a.md'):
            write_config(template / rel, 'x\n')
        copied = copy_template(template, tmp_path / 'd', 'packages', 'n', dry=True, order=str.lower)
        assert copied.created == ['a.md', 'B.md']

    def it_ends_a_file_with_a_newline_and_keeps_an_empty_one_empty(tmp_path):
        write_config(tmp_path / 't' / 'a', 'no newline')
        write_config(tmp_path / 't' / 'b', '')
        copy_template(tmp_path / 't', tmp_path / 'd', 'packages', 'n')
        assert (tmp_path / 'd/a').read_text() == 'no newline\n' and (tmp_path / 'd/b').read_text() == ''

    def it_adds_the_execute_bits_the_umask_allows(tmp_path):
        write_config(tmp_path / 't' / 'run', '#!/bin/sh\n').chmod(0o700)
        mask = os.umask(0o022)
        try:
            copy_template(tmp_path / 't', tmp_path / 'd', 'packages', 'n')
        finally:
            os.umask(mask)
        assert (tmp_path / 'd/run').stat().st_mode & 0o777 == 0o755

    def it_copies_bytes_as_awk_and_sed_did(tmp_path):
        (tmp_path / 't').mkdir()
        (tmp_path / 't' / 'run.bat').write_bytes(b'echo {{x}}\r\nexit\r\n')
        (tmp_path / 't' / 'logo.png').write_bytes(b'\x89PNG\r\n\x1a\n\xff\x00')
        copy_template(tmp_path / 't', tmp_path / 'd', 'packages', 'n', fill=lambda text: text.replace('{{x}}', 'y'))
        assert (tmp_path / 'd/run.bat').read_bytes() == b'echo y\r\nexit\r\n'
        assert (tmp_path / 'd/logo.png').read_bytes() == b'\x89PNG\r\n\x1a\n\xff\x00\n'


def describe_collate():
    def it_sorts_by_code_point_in_c_and_c_utf8():
        assert collate.sort(['b', '.a', 'A'], {'LANG': 'C.UTF-8'}) == ['.a', 'A', 'b']
        assert collate.sort(['b', '.a', 'A'], {}) == ['.a', 'A', 'b']

    def it_takes_lc_all_over_lang():
        assert collate.locale_name({'LC_ALL': 'C', 'LANG': 'en_US.UTF-8'}) == 'C'

    def it_sorts_as_sort_does_in_en_us():
        names = ['/t/.claude/x', '/t/CLAUDE.md', '/t/docs-x/b', '/t/docs/a', '/t/README.md', '/t/a b', '/t/_x', '/t/B']
        env = {'LC_ALL': 'en_US.UTF-8', 'PATH': '/usr/bin:/bin'}
        if collate.locale_name(env) != 'en_US.UTF-8' or collate.sort(['B', 'a'], env) == ['B', 'a']:
            pytest.skip('no en_US.UTF-8 locale on this machine')
        sort = subprocess.run(['sort'], input='\n'.join(names) + '\n', capture_output=True, text=True, env=env,
                              check=True).stdout.splitlines()
        assert collate.sort(names, env) == sort

    def it_falls_back_to_c_for_a_locale_the_machine_lacks():
        assert collate.sort(['b', 'A'], {'LANG': 'xx_NOPE.UTF-8'}) == ['A', 'b']


def describe_remove_section():
    def it_removes_the_section_with_its_comments_as_git_does(tmp_path):
        path = write_config(tmp_path / 'm', '# top\n[package "a"]\n\t# note\n\tpath = src/a\n[package "b"]\n'
                                            '\tpath = src/b\n')
        assert ConfigFile(path).remove_section('package.a') == 1
        assert path.read_text() == '# top\n[package "b"]\n\tpath = src/b\n'

    def it_refuses_a_section_that_is_not_there(tmp_path):
        with pytest.raises(ConfigError):
            ConfigFile(write_config(tmp_path / 'm', '[a]\n\tb = 1\n')).remove_section('package.x')


def describe_manifest():
    @pytest.fixture
    def kit(instance):
        root = instance.renderer
        for rel in ('tool/x', 'ros/sub/package.xml', 'web/node_modules/m/package.xml', 'a/1/2/3/package.xml'):
            write_config(root / 'src' / rel, '')
        return manifest.Manifest(instance.context(LANG='C.UTF-8'), Workspace(root))

    def it_finds_the_packages_four_levels_down_outside_pruned_folders(kit):
        assert kit.available() == [('a', 'a'), ('ros', 'ros'), ('sub', 'ros/sub'), ('tool', 'tool'), ('web', 'web')]

    def it_adds_links_and_reports_names_it_cannot_find(kit):
        lines, missing = kit.add(['sub', 'nope'])
        assert lines == ['  + sub -> ../src/ros/sub'] and missing == ['nope']
        assert os.readlink(kit.packages / 'sub') == '../src/ros/sub'

    def it_raises_with_the_sync_lines_for_an_unknown_package(instance, kit):
        with pytest.raises(manifest.NoPackage) as raised:
            manifest.add(kit.context, Workspace(instance.renderer), 'nope')
        assert raised.value.lines == [] and str(raised.value) == "no package 'nope' under src/"

    def it_checks_without_changing_anything(kit):
        kit.config().set('package.tool.path', 'src/tool')
        lines, changes = kit.sync(check=True)
        assert changes == 1 and not kit.packages.exists()
        assert lines[-1] == 'ws manifest: packages/ is out of date (1 change(s)); run: ws manifest sync'

    def it_pads_names_by_bytes_as_printf_does():
        assert manifest.padded('é') == 'é' + ' ' * 34 and len(manifest.padded('ab')) == 36

    def it_says_in_one_line_that_packages_is_not_a_folder(instance, kit, capsys):
        kit.config().set('package.tool.path', 'src/tool')
        kit.packages.write_text('')
        assert manifest.main(instance.context(target=str(instance.renderer)), ['sync']) == 1
        assert capsys.readouterr().err == f'ws manifest: {kit.packages}: File exists\n'

    def it_seeds_the_manifest_from_the_links(kit):
        kit.packages.mkdir()
        os.symlink('../src/tool', kit.packages / 'tool')
        os.symlink('/elsewhere', kit.packages / 'out')
        assert kit.seed() == ['ws manifest: .ws/manifest made from the 1 link(s) of packages/']
        assert kit.entries() == [('tool', 'src/tool')]


def describe_package():
    def it_fills_the_placeholders_in_turn():
        fill = package.fill([('{{name}}', 'n'), ('{{description}}', 'has {{date}}'), ('{{date}}', 'D')])
        assert fill('{{name}}: {{description}}\n') == 'n: has D\n'

    def it_adds_a_folder_to_the_vs_code_file_once(tmp_path):
        code = write_config(tmp_path / 'w.code-workspace', '{"folders": []}')
        assert package.add_folder(code, 'src/a', 'a') == '   vscode src/a added to w.code-workspace'
        assert package.add_folder(code, 'src/a', 'a') is None

    def it_refuses_a_vs_code_file_that_is_not_plain_json(tmp_path):
        with pytest.raises(ValueError):
            package.add_folder(write_config(tmp_path / 'w.code-workspace', '{// x\n}'), 'src/a', 'a')

    def it_wants_a_kind_in_a_workspace_that_is_not_of_kind_packages(instance):
        with pytest.raises(package.Refused, match='buildconf lists the packages'):
            package.template_for(instance.context(), Workspace(instance.robots_sim), '', 'x')


def describe_workspace():
    def it_takes_basename_as_basename_1_does():
        assert workspace.basename('https://x/org/conf.git', '.git') == 'conf'
        assert workspace.basename('.git', '.git') == '.git'
        assert workspace.basename('a/b/') == 'b'

    def it_drops_the_group_line_without_a_group():
        fill = workspace.fill([('{{name}}', 'n'), ('{{group}}', 'n')], drop_group=True)
        assert fill('[workspace]\n\tname = {{name}}\n\tgroup = {{group}}\n') == '[workspace]\n\tname = n\n'

    def it_refuses_a_name_the_instance_lists(instance, capsys):
        with open(instance.ws / '.ws/config', 'a') as config:
            config.write('[workspace "ghost"]\n\tpath = g\n')
        assert workspace.main(instance.context(), ['new', 'ghost', '--kind', 'packages']) == 2
        assert capsys.readouterr().err == "ws workspace new: the instance lists a workspace 'ghost' already\n"
