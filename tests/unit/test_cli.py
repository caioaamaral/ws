"""ws.cli: the options before the command, help, the removed commands and the dispatch."""
import pytest

from ws import cli


def describe_options():
    def it_reads_dash_c_in_both_spellings():
        assert cli.parse_options(['-C', 'renderer', 'ls']) == ('renderer', 0, ['ls'])
        assert cli.parse_options(['-Crenderer', 'ls']) == ('renderer', 0, ['ls'])

    def it_reads_quiet_and_verbose():
        assert cli.parse_options(['-q', 'ls'])[1] == -1
        assert cli.parse_options(['-v', '-C', 'x', 'ls']) == ('x', 1, ['ls'])

    def it_stops_at_the_command():
        assert cli.parse_options(['claude', '-C', 'x']) == (None, 0, ['claude', '-C', 'x'])

    def it_refuses_dash_c_without_a_workspace():
        with pytest.raises(cli.Usage, match='-C needs a workspace'):
            cli.parse_options(['-C'])


def describe_main():
    def it_names_the_replacement_of_a_removed_command(instance, monkeypatch, capsys):
        monkeypatch.setenv('HOME', str(instance.home))
        assert cli.main(['root']) == 2
        assert capsys.readouterr().err == "ws root: removed: use 'ws config workspace.root' (another workspace: " \
                                          "ws -C <name> config workspace.root)\n"

    def it_refuses_an_unknown_command(instance, monkeypatch, capsys):
        monkeypatch.setenv('HOME', str(instance.home))
        assert cli.main(['frobnicate']) == 2
        assert capsys.readouterr().err == "ws: no command 'frobnicate' (see: ws help)\n"

    def it_refuses_an_unknown_workspace_after_dash_c(instance, monkeypatch, capsys):
        monkeypatch.setenv('HOME', str(instance.home))
        assert cli.main(['-C', 'nope', 'ls']) == 2
        assert capsys.readouterr().err == "ws: no workspace 'nope' (see: ws ls)\n"

    def it_names_only_the_program_for_a_config_error_before_the_command(instance, monkeypatch, capsys):
        monkeypatch.setenv('HOME', str(instance.home))
        config = instance.home / '.config' / 'ws' / 'config'
        config.parent.mkdir(parents=True)
        config.write_text('[include]\n\tpath = x\n')
        assert cli.main(['-C', 'renderer', 'ls']) == 1
        assert capsys.readouterr().err.startswith(f'ws: {config}:1: [include] is not supported')


def describe_usage():
    def it_lists_the_commands_that_run_anywhere_outside_a_workspace(instance):
        lines = cli.usage(instance.context())
        assert lines[0] == 'usage: ws [-C <workspace>] [-q|-v] <command> [args...]'
        assert any(line.startswith('  ls ') for line in lines)
        assert lines[-3].startswith('in a workspace (ws activate <name>, or -C <name>): ')

    def it_heads_the_help_with_the_workspace_inside_one(instance):
        lines = cli.usage(instance.context(WS_ACTIVE=str(instance.renderer)))
        assert lines[0] == f'renderer (packages) at {instance.renderer}'.replace(str(instance.home), '~')
        assert any(line.startswith('  config ') for line in lines)

    def it_takes_a_bash_commands_summary_from_its_second_line(tmp_path, instance):
        lib = tmp_path / 'tool' / 'lib' / 'ws'
        lib.mkdir(parents=True)
        (lib / 'ws-status').write_text('#!/usr/bin/env bash\n# ws: what is not committed\n')
        (lib / 'ws-status').chmod(0o755)
        context = instance.context(WS_TOOL=str(tmp_path / 'tool'))
        assert cli.exists(context, 'status') and cli.summary(context, 'status') == 'what is not committed'
        assert not cli.exists(context, 'manifest')
