"""ws.documents.setup, mdquill's part: the lookup folder and the guards of the folder roles' kinds."""
import pytest

from ws.documents.setup import guard_folder_kinds, mdquill_setup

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
