"""ws.workspace: what a workspace is, the search, and which one a command acts on."""
import os

import pytest

from conftest import make_workspace, write_config
from ws.workspace import NoWorkspace, Workspace, Workspaces, is_workspace, looks_like_path


def names(workspaces):
    return [workspace.name for workspace in workspaces]


def describe_a_workspace():
    def it_is_a_folder_holding_ws_config(instance):
        assert is_workspace(instance.renderer)
        assert not is_workspace(instance.ws / 'robots' / 'notes')

    def it_reads_its_name_kind_and_group(instance):
        workspace = Workspace(instance.robots_sim)
        assert (workspace.name, workspace.kind, workspace.group) == ('robots-sim', 'autoproj', 'robots')
        assert not workspace.isolated and not workspace.is_instance

    def it_is_isolated_when_its_config_says_so(tmp_path):
        assert Workspace(make_workspace(tmp_path, 'alone', extra='\tisolated = true\n')).isolated

    def it_takes_only_the_literal_true_as_common_sh_does(tmp_path):
        assert not Workspace(make_workspace(tmp_path / 'a', 'a', extra='\tisolated = yes\n')).isolated
        assert not Workspace(make_workspace(tmp_path / 'b', 'b', extra='\tisolated\n')).isolated

    def it_lists_the_workspaces_an_instance_holds(instance):
        assert Workspace(instance.ws).listed() == [('robots-sim', 'robots/robots-sim', ''), ('renderer', 'renderer', '')]


def describe_the_search():
    def it_looks_in_home_and_two_levels_below_by_default(instance):
        assert names(Workspaces(instance.context()).all()) == ['hub-1', 'renderer', 'robots-sim']

    def it_uses_the_globs_of_ws_search_instead(instance, tmp_path):
        make_workspace(tmp_path / 'other' / 'far', 'far')
        write_config(instance.home / '.config/ws/config', f'[ws]\n\tsearch = {tmp_path}/other/*/\n')
        assert names(Workspaces(instance.context()).all()) == ['far']

    def it_expands_a_leading_tilde_in_ws_search(instance):
        write_config(instance.home / '.config/ws/config', '[ws]\n\tsearch = ~/ws/*/\n')
        assert names(Workspaces(instance.context()).all()) == ['renderer']

    def it_finds_a_workspace_once_through_a_link(instance):
        os.symlink(instance.renderer, instance.ws / 'robots' / 'renderer-link')
        assert names(Workspaces(instance.context()).all()).count('renderer') == 1


def describe_find():
    def it_finds_by_name(instance):
        assert Workspaces(instance.context()).find('robots-sim').root == instance.robots_sim

    def it_finds_by_path(instance):
        assert Workspaces(instance.context()).find(str(instance.renderer)).name == 'renderer'

    def it_expands_a_tilde_path(instance):
        assert Workspaces(instance.context()).find('~/ws/renderer').name == 'renderer'

    def it_finds_nothing_for_an_unknown_name_or_a_folder_that_is_not_one(instance):
        workspaces = Workspaces(instance.context())
        assert workspaces.find('nope') is None
        assert workspaces.find(str(instance.ws / 'robots' / 'notes')) is None

    def it_tells_a_path_from_a_name():
        assert looks_like_path('./x') and looks_like_path('.') and looks_like_path('~')
        assert not looks_like_path('robots-sim')


def describe_holding_and_containing():
    def it_takes_the_deepest_workspace_holding_a_path(instance):
        (instance.robots_sim / 'src' / 'arm').mkdir(parents=True)
        workspaces = Workspaces(instance.context())
        assert workspaces.holding(str(instance.robots_sim / 'src' / 'arm')).name == 'robots-sim'
        assert workspaces.holding(str(instance.ws / 'robots' / 'notes')).name == 'hub-1'

    def it_stops_below_the_instance_for_documents(instance):
        workspaces = Workspaces(instance.context())
        assert workspaces.containing(str(instance.ws / 'robots' / 'notes' / 'a.md')) is None
        assert workspaces.containing(str(instance.renderer / 'plans' / 'p.md')).name == 'renderer'

    def it_finds_the_instance_at_home(instance):
        assert Workspaces(instance.context()).instance().name == 'hub-1'


def describe_resolve():
    def it_prefers_the_target_given_with_dash_c(instance):
        context = instance.context(target='renderer', WS_ACTIVE=str(instance.robots_sim))
        resolved = Workspaces(context).resolve()
        assert (resolved.workspace.name, resolved.source) == ('renderer', 'target')

    @pytest.mark.parametrize('variable, source', [('WS_TARGET', 'ws-target'), ('WS_ACTIVE', 'ws-active'),
                                                  ('CLAUDE_PROJECT_DIR', 'claude-project-dir')])
    def it_then_reads_the_environment_in_order(instance, variable, source):
        resolved = Workspaces(instance.context(**{variable: str(instance.renderer)})).resolve()
        assert (resolved.workspace.name, resolved.source) == ('renderer', source)

    def it_skips_a_variable_that_names_no_workspace(instance):
        context = instance.context(WS_TARGET='/nowhere', CLAUDE_PROJECT_DIR=str(instance.renderer))
        assert Workspaces(context).resolve().source == 'claude-project-dir'

    def it_never_guesses_from_the_current_folder(instance, monkeypatch):
        monkeypatch.chdir(instance.renderer)
        assert Workspaces(instance.context()).resolve() is None

    def it_says_how_to_pick_one_when_there_is_none(instance):
        with pytest.raises(NoWorkspace, match=r'ws manifest: no active workspace \(ws activate <name>, or ws -C'):
            Workspaces(instance.context()).require('manifest')
