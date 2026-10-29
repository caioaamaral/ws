"""ws.commands.bootstrap: the pieces of `ws bootstrap` the recorded cases do not reach."""
import logging
import os

import pytest

from conftest import make_workspace
from ws.commands import bootstrap
from ws.documents import DocumentError


def describe_url_basename():
    def it_drops_the_git_suffix_and_trailing_slashes():
        assert bootstrap.url_basename('https://host/group/conf.git') == 'conf'
        assert bootstrap.url_basename('/srv/repos/conf/') == 'conf'

    def it_keeps_a_name_that_is_only_the_suffix():
        assert bootstrap.url_basename('/srv/.git') == '.git'


def describe_parse():
    def it_takes_a_url_and_a_path():
        assert bootstrap.parse(['u', 'p']) == ('u', 'p')

    def it_answers_help_even_after_a_url():
        assert bootstrap.parse(['u', '--help']) is None

    def it_refuses_an_option_or_a_third_argument():
        with pytest.raises(bootstrap.Die, match='unknown option --'):
            bootstrap.parse(['--'])
        with pytest.raises(bootstrap.Die, match='too many arguments'):
            bootstrap.parse(['a', 'b', 'c'])


def describe_same_tree():
    def it_compares_names_kinds_and_bytes(tmp_path):
        left, right = tmp_path / 'left', tmp_path / 'right'
        for side in (left, right):
            (side / 'role').mkdir(parents=True)
            (side / 'role' / 'README.md').write_text('same\n')
        assert bootstrap.same_tree(left, right)
        (right / 'role' / 'README.md').write_text('other\n')
        assert not bootstrap.same_tree(left, right)

    def it_finds_an_extra_entry(tmp_path):
        left, right = tmp_path / 'left', tmp_path / 'right'
        left.mkdir()
        (right / 'old').mkdir(parents=True)
        assert not bootstrap.same_tree(left, right)


def describe_empty():
    def it_reads_a_file_as_not_empty_as_ls_lists_it(tmp_path):
        (tmp_path / 'file').touch()
        assert not bootstrap.empty(tmp_path / 'file')
        assert bootstrap.empty(tmp_path / 'missing')
        (tmp_path / 'folder').mkdir()
        assert bootstrap.empty(tmp_path / 'folder')


def describe_requirements():
    def it_says_the_engine_is_missing_for_unreal_dev(instance, tmp_path, monkeypatch, capsys):
        monkeypatch.setattr(bootstrap, 'UNREAL', tmp_path / 'engine')
        bootstrap.requirements(instance.context(PATH=str(tmp_path / 'none')), ['unreal-dev'])
        out = capsys.readouterr().out
        assert f'  missing {tmp_path}/engine: the engine, installed once per machine (unreal-dev)\n' in out
        assert '  missing git: sudo apt install git\n' in out
        assert 'ruby' not in out

    def it_says_nothing_when_all_is_there(instance, tmp_path, monkeypatch, capsys):
        monkeypatch.setattr(bootstrap, 'UNREAL', tmp_path)
        bin_dir = tmp_path / 'bin'
        bin_dir.mkdir()
        for name in ('git', 'python3', 'claude', 'gh', 'uv', 'ruby'):
            (bin_dir / name).write_text('#!/bin/sh\n')
            (bin_dir / name).chmod(0o755)
        bootstrap.requirements(instance.context(PATH=str(bin_dir)), ['autoproj', 'unreal-dev'])
        assert capsys.readouterr().out == ''


def describe_prepare():
    def it_prints_the_unreal_dev_steps_with_the_buildconf_folder(instance, tmp_path, monkeypatch, capsys):
        root = make_workspace(tmp_path / 'game', 'game', 'unreal-dev',
                              extra='[source]\n\turl = /srv/conf.git\n\tpath = buildconf\n')
        (root / 'buildconf').mkdir()
        monkeypatch.setattr(bootstrap, 'housekeeping', lambda context, root, name: None)
        bootstrap.prepare(instance.context(), root)
        out = capsys.readouterr().out
        assert '  ok      buildconf/ (its upstream, /srv/conf.git)\n' in out
        assert f'./buildconf/bootstrap.sh --skip-deps --workspace-dir {root}\n' in out

    def it_prints_nothing_more_once_src_holds_something(instance, tmp_path, monkeypatch, capsys):
        root = make_workspace(tmp_path / 'game', 'game', 'unreal-dev')
        (root / 'src' / 'engine-plugin').mkdir(parents=True)
        monkeypatch.setattr(bootstrap, 'housekeeping', lambda context, root, name: None)
        bootstrap.prepare(instance.context(), root)
        assert 'by hand' not in capsys.readouterr().out


def describe_documents():
    def it_says_a_failed_step_as_ws_document_and_goes_on(instance, monkeypatch, capsys):
        from ws.documents import setup

        def failing(context, say):
            say('set ~/ws: merge driver')
            raise DocumentError('mdtrack git-setup ~/ws: boom')
        monkeypatch.setattr(setup, 'git_setup', failing)
        bootstrap.documents(instance.context())
        captured = capsys.readouterr()
        assert captured.err == 'ws document: mdtrack git-setup ~/ws: boom\n'
        assert captured.out.endswith('ws bootstrap: trackable files and mdquill\n  set ~/ws: merge driver\n')

    def it_prints_two_spaces_when_a_failed_step_said_nothing(instance, monkeypatch, capsys):
        from ws.documents import setup
        monkeypatch.setattr(setup, 'git_setup', lambda context, say: (_ for _ in ()).throw(DocumentError('x')))
        bootstrap.documents(instance.context())
        assert capsys.readouterr().out.endswith('mdquill\n  \n')


    def it_goes_on_after_any_error_of_the_setup(instance, monkeypatch, capsys):
        from ws.documents import setup
        monkeypatch.setattr(setup, 'mdquill_setup', lambda context, say: (_ for _ in ()).throw(
            ValueError('bad section header')))
        bootstrap.documents(instance.context())
        assert capsys.readouterr().err == 'ws document: bad section header\n'


def describe_clone():
    def it_says_the_clone_failed_when_git_is_missing(instance, capsys):
        with pytest.raises(bootstrap.Die, match='git clone /srv/x.git failed'):
            bootstrap.clone(instance.context(PATH='/nowhere'), '/srv/x.git', instance.home / 'x')
        assert capsys.readouterr().err.startswith('ws bootstrap: git: ')


def describe_set_key():
    def it_says_ws_config_then_gives_the_logger_back(instance, monkeypatch, capsys):
        from ws import console
        console.setup('bootstrap', -1)
        before = logging.getLogger('ws').handlers
        from ws.commands import config

        def warn(context, args):
            logging.getLogger('ws.commands.config').warning('said')
            return 0
        monkeypatch.setattr(config, 'main', warn)
        assert bootstrap.set_key(instance.context(), 'metrics.telemetry', 'true') == 0
        assert capsys.readouterr().err == 'ws config: said\n'
        assert logging.getLogger('ws').handlers == before
        assert logging.getLogger('ws').level == logging.ERROR


def describe_instance_links():
    def it_prints_the_findings_as_the_step_lines(instance, monkeypatch, capsys):
        from ws.lib import links
        monkeypatch.setattr(links, 'findings', lambda root, home: [
            ('section', 'the instance\'s links'), ('made', 'plans/a -> ../a/plans'), ('ok', 'fine'),
            ('problem', 'broken'), ('note', 'later')])
        bootstrap.instance_links(instance.context(), instance.ws)
        assert capsys.readouterr().out == ("\nws bootstrap: the instance's links\n  link    plans/a -> ../a/plans\n"
                                           '  ok      fine\n  note    broken\n  note    later\n')


def describe_place():
    def it_moves_nothing_of_an_instance_whose_files_ws_holds(instance, tmp_path, monkeypatch):
        source = make_workspace(tmp_path / 'source', 'hub-9', 'instance')
        (source / 'README.md').write_text('theirs\n')
        (source / 'other.md').write_text('theirs\n')

        def fake_clone(context, url, path, branch=''):
            import shutil
            shutil.copytree(source, path)
        monkeypatch.setattr(bootstrap, 'clone', fake_clone)
        home = instance.home / 'fresh'
        home.mkdir()
        (home / 'README.md').write_text('mine\n')
        with pytest.raises(bootstrap.Die, match=r'^~/fresh holds README.md already'):
            bootstrap.from_url(instance.context(WS_HOME=str(home)), '/srv/hub-9.git', '')
        assert os.listdir(home) == ['README.md'] and (home / 'README.md').read_text() == 'mine\n'


def describe_from_url():
    def it_puts_the_clone_in_place_of_an_empty_folder(instance, tmp_path, monkeypatch, capsys):
        source = make_workspace(tmp_path / 'source', 'sim', 'packages', 'grp')

        def fake_clone(context, url, path, branch=''):
            import shutil
            shutil.copytree(source, path)
        monkeypatch.setattr(bootstrap, 'clone', fake_clone)
        context = instance.context()
        target = context.home / 'grp' / 'sim'
        target.mkdir(parents=True)
        assert bootstrap.from_url(context, '/srv/sim.git', '') == target
        assert (target / '.ws' / 'config').is_file() and not (target / 'clone').exists()
        assert not [name for name in os.listdir(context.home) if name.startswith('.bootstrap.')]

    def it_leaves_no_staging_folder_when_the_clone_fails(instance, monkeypatch):
        def failing_clone(context, url, path, branch=''):
            path.mkdir(parents=True)
            raise bootstrap.Die(f'git clone {url} failed')
        monkeypatch.setattr(bootstrap, 'clone', failing_clone)
        context = instance.context()
        with pytest.raises(bootstrap.Die, match='failed'):
            bootstrap.from_url(context, '/srv/sim.git', '')
        assert not [name for name in os.listdir(context.home) if name.startswith('.bootstrap.')]

    def it_refuses_a_workspace_with_no_name(instance, tmp_path, monkeypatch, capsys):
        source = tmp_path / 'source'
        (source / '.ws').mkdir(parents=True)
        (source / '.ws' / 'config').write_text('[workspace]\n\tkind = packages\n')

        def fake_clone(context, url, path, branch=''):
            import shutil
            shutil.copytree(source, path)
        monkeypatch.setattr(bootstrap, 'clone', fake_clone)
        home = instance.home / 'fresh'
        home.mkdir()
        (home / 'notes.md').write_text('mine\n')
        context = instance.context(WS_HOME=str(home))
        with pytest.raises(bootstrap.Die, match=r'^/srv/anon.git names no workspace \(no workspace.name in its '
                                                 r'.ws/config\): give a <path>$'):
            bootstrap.from_url(context, '/srv/anon.git', '')
        assert os.listdir(home) == ['notes.md']

    @pytest.mark.parametrize('link', ['empty', 'dangling'])
    def it_refuses_a_link_at_the_target(instance, tmp_path, monkeypatch, link):
        source = make_workspace(tmp_path / 'source', 'sim', 'packages', 'grp')

        def fake_clone(context, url, path, branch=''):
            import shutil
            shutil.copytree(source, path)
        monkeypatch.setattr(bootstrap, 'clone', fake_clone)
        context = instance.context()
        elsewhere = tmp_path / 'elsewhere'
        if link == 'empty':
            elsewhere.mkdir()
        (context.home / 'grp').mkdir()
        os.symlink(elsewhere, context.home / 'grp' / 'sim')
        with pytest.raises(bootstrap.Die, match=r'^~/ws/grp/sim exists already \(give a <path>\)$'):
            bootstrap.from_url(context, '/srv/sim.git', '')
        assert os.readlink(context.home / 'grp' / 'sim') == str(elsewhere)
        assert not elsewhere.exists() or os.listdir(elsewhere) == []

    @pytest.mark.parametrize('name, group', [('../outside', ''), ('..', ''), ('sim', 'grp/../..'), ('sim', '/abs')])
    def it_refuses_a_name_that_leads_out_of_its_place(instance, tmp_path, monkeypatch, name, group):
        source = tmp_path / 'source'
        (source / '.ws').mkdir(parents=True)
        (source / '.ws' / 'config').write_text(
            f'[workspace]\n\tname = {name}\n\tkind = packages\n' + (f'\tgroup = {group}\n' if group else ''))

        def fake_clone(context, url, path, branch=''):
            import shutil
            shutil.copytree(source, path)
        monkeypatch.setattr(bootstrap, 'clone', fake_clone)
        (instance.home / 'outside').mkdir()
        context = instance.context()
        with pytest.raises(bootstrap.Die, match=r'which is no folder below ~/ws: give a <path>$'):
            bootstrap.from_url(context, '/srv/sim.git', '')
        assert (instance.home / 'outside').is_dir()
