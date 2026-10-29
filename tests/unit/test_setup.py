"""ws.documents.setup, mdquill's part: the lookup folder, the guards of the folder roles' kinds and the lookup
policy's lines."""
import json

import pytest

from ws.documents.setup import guard_folder_kinds, lookup_lines, mdquill_setup
from ws.workspace import Workspace

ROLES = ('[role "plan"]\n\tkind = plan\n\tshape = folder\n[role "report"]\n\tkind = check\n\tshape = folder\n'
         '[role "issue"]\n\tkind = issue\n')


@pytest.fixture
def mdquill(tmp_path):
    folder = tmp_path / 'tools'
    folder.mkdir()
    (folder / 'mdquill').write_text('#!/bin/sh\n')
    (folder / 'mdquill').chmod(0o755)
    return f'{folder}:/usr/bin:/bin'


def describe_mdquill_setup():
    def it_adds_the_ws_folder_to_mdquills_lookup_once(instance, mdquill):
        said = []
        context = instance.context(PATH=mdquill)
        mdquill_setup(context, said.append)
        config = instance.home / '.config' / 'mdquill' / 'config'
        assert config.read_text() == '[lookup]\n\tdirs = .mdquill .ws/mdquill\n'
        assert said == ['set ~/.config/mdquill/config: [lookup] dirs += .ws/mdquill']
        said.clear()
        mdquill_setup(context, said.append)
        assert said == []

    def it_keeps_the_folders_mdquill_had(instance, mdquill):
        config = instance.home / '.config' / 'mdquill' / 'config'
        config.parent.mkdir(parents=True)
        config.write_text('[lookup]\n\tdirs = .kinds\n')
        mdquill_setup(instance.context(PATH=mdquill), lambda line: None)
        assert config.read_text() == '[lookup]\n\tdirs = .kinds .ws/mdquill\n'

    def it_does_nothing_without_mdquill(instance):
        mdquill_setup(instance.context(PATH='/nowhere'), lambda line: None)
        assert not (instance.home / '.config' / 'mdquill').exists()


def lookup_config(root):
    return root / '.ws' / 'mdquill' / 'config'


def describe_lookup_lines():
    def it_ends_the_walk_at_the_instance_once(instance, mdquill):
        context, hub = instance.context(PATH=mdquill), Workspace(instance.ws)
        assert lookup_lines(context, hub, fix=False) == [
            ('problem', 'mdquill lookup: ~/ws/.ws/mdquill/config should have root = true (fix: ws housekeeping)')]
        assert lookup_lines(context, hub, fix=True) == [('fixed', 'mdquill lookup: root = true in ~/ws/.ws/mdquill/config')]
        assert lookup_config(instance.ws).read_text() == '[lookup]\n\troot = true\n'
        assert lookup_lines(context, hub, fix=False) == [('ok', 'mdquill lookup: root = true (~/ws/.ws/mdquill/config)')]

    def it_puts_the_instance_first_when_its_order_says_so_and_takes_it_back(instance, mdquill):
        config = instance.ws / '.ws' / 'config'
        before = config.read_text()
        config.write_text(before + '[lookup]\n\torder = instance-first\n')
        context, hub = instance.context(PATH=mdquill), Workspace(instance.ws)
        lookup_lines(context, hub, fix=True)
        assert lookup_config(instance.ws).read_text() == '[lookup]\n\troot = true\n\torder = outer-first\n'
        config.write_text(before)
        assert lookup_lines(context, Workspace(instance.ws), fix=True) == [
            ('fixed', 'mdquill lookup: no order line in ~/ws/.ws/mdquill/config')]
        assert lookup_config(instance.ws).read_text() == '[lookup]\n\troot = true\n'

    def it_ends_an_isolated_workspaces_walk_and_names_the_rows_it_hides(instance, tmp_path):
        tools = tmp_path / 'tools'
        tools.mkdir()
        hidden = f'{instance.renderer}/notes/a.md: its row in ~/ws/.ws/mdquill is out of the document\'s walk'
        other = f'{instance.robots_sim}/b.md: its row in ~/ws/.ws/mdquill is out of the document\'s walk'
        (tools / 'warnings.json').write_text(json.dumps({'warnings': [hidden, other]}))
        (tools / 'mdquill').write_text(f'#!/bin/sh\n[ "$1" = check ] && cat {tools / "warnings.json"}\n')
        (tools / 'mdquill').chmod(0o755)
        config = instance.renderer / '.ws' / 'config'
        config.write_text(config.read_text() + '\tisolated = true\n')
        found = lookup_lines(instance.context(PATH=f'{tools}:/usr/bin:/bin'), Workspace(instance.renderer), fix=True)
        assert found == [('fixed', 'mdquill lookup: root = true in ~/ws/renderer/.ws/mdquill/config'), ('note', hidden)]

    def it_takes_the_root_back_from_a_workspace_that_is_not_isolated(instance, mdquill):
        lookup_config(instance.renderer).parent.mkdir(parents=True)
        lookup_config(instance.renderer).write_text('[lookup]\n\troot = yes\n')
        context, renderer = instance.context(PATH=mdquill), Workspace(instance.renderer)
        assert lookup_lines(context, renderer, fix=True) == [
            ('fixed', 'mdquill lookup: no root line in ~/ws/renderer/.ws/mdquill/config')]
        assert lookup_lines(context, renderer, fix=False) == [
            ('ok', 'mdquill lookup: no root line (~/ws/renderer/.ws/mdquill/config)')]

    def it_does_nothing_without_mdquill(instance):
        assert lookup_lines(instance.context(PATH='/nowhere'), Workspace(instance.ws), fix=True) == []
        assert not lookup_config(instance.ws).exists()


def describe_guard_folder_kinds():
    def it_guards_the_kinds_of_the_folder_roles_only_once(instance):
        config = instance.ws / '.ws' / 'config'
        config.write_text(config.read_text() + ROLES)
        said = []
        guard_folder_kinds(instance.context(), said.append)
        guards = instance.ws / '.ws' / 'mdquill' / 'config'
        assert guards.read_text() == ('[kind "check"]\n\tvia = ws document write\n'
                                      '[kind "plan"]\n\tvia = ws document write\n')
        assert len(said) == 2 and said[0].endswith(': [kind "check"] via = ws document write')
        said.clear()
        guard_folder_kinds(instance.context(), said.append)
        assert said == []


def describe_a_config_mdquill_cannot_take():
    def it_fails_the_step_naming_the_file_with_exit_status_1(instance, mdquill):
        from ws.documents import DocumentError
        config = instance.home / '.config' / 'mdquill' / 'config'
        config.parent.mkdir(parents=True)
        config.write_text('[lookup]\n\tdirs = .a\n\tdirs = .b\n')
        with pytest.raises(DocumentError, match=f'{config}: warning: lookup.dirs has multiple values'):
            mdquill_setup(instance.context(PATH=mdquill), lambda line: None)
