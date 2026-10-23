"""The ported commands end to end in process (`ws.cli.main`), on the made-up instance, against the recorded outputs."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import TOOL, write_config
from ws import cli

RECORDED = Path(__file__).parent / 'recorded'


@pytest.fixture
def ws(instance, monkeypatch, capsys):
    """Run `ws <args>` in process as the user of the made-up instance: (exit code, stdout, stderr)."""
    monkeypatch.setenv('HOME', str(instance.home))
    monkeypatch.setenv('PATH', '/usr/bin:/bin')
    monkeypatch.chdir('/')

    def run(*args, **environ):
        for name, value in environ.items():
            monkeypatch.setenv(name, value)
        code = cli.main(list(args))
        captured = capsys.readouterr()
        for name in environ:
            monkeypatch.delenv(name)
        return code, captured.out.replace(str(instance.home), '<home>'), captured.err
    return run


def recorded(name):
    return (RECORDED / name).read_text()


def describe_help():
    def it_prints_the_recorded_help_outside_a_workspace(ws):
        assert ws('help') == (0, recorded('help-outside.txt'), '')

    def it_prints_the_recorded_help_inside_one(ws, instance):
        assert ws('help', WS_ACTIVE=str(instance.renderer)) == (0, recorded('help-inside.txt'), '')


def describe_ls():
    def it_prints_the_recorded_table(ws):
        assert ws('ls') == (0, recorded('ls.txt'), '')

    def it_marks_the_active_workspace(ws, instance):
        assert ws('ls', WS_ACTIVE=str(instance.renderer)) == (0, recorded('ls-active.txt'), '')

    def it_lists_the_others_and_warns_when_a_workspaces_config_cannot_be_read(ws, instance):
        config = write_config(instance.ws / 'broken' / '.ws' / 'config', '[include]\n\tpath = x\n')
        code, out, err = ws('ls')
        assert code == 0 and 'renderer' in out and 'robots-sim' in out
        assert err.startswith(f'ws ls: {config}:1: [include] is not supported') and err.endswith('(read as empty)\n')
        assert ws('-C', 'renderer', 'config', 'workspace.name')[:2] == (0, 'renderer\n')


def describe_config():
    def it_lists_the_files_keys_then_the_computed_ones(ws):
        assert ws('-C', 'renderer', 'config', '--list') == (0, recorded('config-list.txt'), '')

    def it_lists_with_origins_and_nul_separators_as_git_does(ws):
        assert ws('-C', 'renderer', 'config', '--list', '-z', '--show-origin') == (
            0, recorded('config-list-z-origin.txt'), '')

    def it_answers_the_computed_keys(ws, instance):
        assert ws('-C', 'renderer', 'config', 'workspace.root')[1] == '<home>/ws/renderer\n'
        assert ws('config', 'workspace.active', WS_ACTIVE=str(instance.renderer))[1] == 'true\n'
        assert ws('-C', 'renderer', 'config', '--get', 'workspace.active')[1] == 'false\n'

    def it_refuses_to_write_a_computed_key(ws):
        code, _, err = ws('-C', 'renderer', 'config', 'workspace.root', '/x')
        assert code == 2 and err == 'ws config: workspace.root is computed (read-only)\n'

    def it_writes_and_unsets_a_key_of_the_workspace(ws, instance):
        assert ws('-C', 'renderer', 'config', 'unreal-dev.sources', ':g:')[0] == 0
        assert '\tsources = :g:\n' in (instance.renderer / '.ws/config').read_text()
        assert ws('-C', 'renderer', 'config', '--unset', 'unreal-dev.sources')[0] == 0
        assert ws('-C', 'renderer', 'config', 'unreal-dev.sources')[0] == 1

    def it_reads_and_adds_to_the_global_config(ws, instance):
        assert ws('config', '--global', '--add', 'ws.search', '~/ws/*/')[0] == 0
        assert ws('config', '--global', '--add', 'ws.search', '~/other/*/')[0] == 0
        assert ws('config', '--global', '--get-all', 'ws.search')[1] == '~/ws/*/\n~/other/*/\n'
        assert (instance.home / '.config/ws/config').is_file()

    def it_lists_nothing_for_a_global_config_not_made_yet(ws):
        assert ws('config', '--global', '--list') == (0, '', '')

    def it_exits_1_for_a_missing_key_as_git_does(ws):
        assert ws('-C', 'renderer', 'config', 'nope.key') == (1, '', '')

    def it_fails_outside_a_workspace_with_one_line(ws):
        code, _, err = ws('config', 'workspace.name')
        assert code == 2 and err == 'ws config: no active workspace (ws activate <name>, or ws -C <name> config ...)\n'

    def it_refuses_gits_other_files(ws):
        code, _, err = ws('-C', 'renderer', 'config', '--system', '--list')
        assert code == 2 and 'is not for ws' in err

    def it_reads_as_git_does(ws, instance):
        config = instance.renderer / '.ws' / 'config'
        with config.open('a') as file:
            file.write('[a]\n\tb = 1\n\tb = 2\n\tflag\n')
        assert ws('-C', 'renderer', 'config', '--show-origin', '--get', 'a.b')[1] == f'file:{config}\t2\n'.replace(
            str(instance.home), '<home>')
        assert ws('-C', 'renderer', 'config', '--get', 'a.flag')[1] == '\n'
        assert ws('-C', 'renderer', 'config', '-z', '--get-regexp', '^a')[1] == 'a.b\n1\0a.b\n2\0a.flag\0'
        assert ws('-C', 'renderer', 'config', '--get-regexp', '^a', '^1')[1] == 'a.b 1\n'
        assert ws('-C', 'renderer', 'config', '--get', 'a.b', '^1')[1] == '1\n'
        assert ws('-C', 'renderer', 'config', '--get-all', 'a.b', 'x') == (1, '', '')

    def it_refuses_a_bad_pattern_with_gits_exit_status(ws):
        assert ws('-C', 'renderer', 'config', '--get-regexp', '[') == (
            6, '', 'ws config: invalid key pattern: [\n')

    def it_says_what_is_wrong_with_the_workspaces_config(ws, instance):
        write_config(instance.renderer / '.ws' / 'config', '[workspace]\n\tname = renderer\n[include]\n\tpath = x\n')
        code, _, err = ws('-C', str(instance.renderer), 'config', '--list')
        assert code == 1 and err.startswith('ws config: ') and 'is not supported' in err

    def it_finds_the_workspace_from_claude_project_dir(ws, instance):
        assert ws('config', 'workspace.name', CLAUDE_PROJECT_DIR=str(instance.robots_sim))[1] == 'robots-sim\n'


def describe_ide():
    def it_opens_the_code_workspace_file_when_there_is_one(ws, instance):
        (instance.renderer / 'renderer.code-workspace').write_text('{}\n')
        assert ws('ide', 'renderer', WS_IDE_DRY_RUN='1')[1] == 'code <home>/ws/renderer/renderer.code-workspace\n'

    def it_opens_the_active_workspace_without_a_name(ws, instance):
        (instance.robots_sim / 'robots-sim.code-workspace').write_text('{}\n')
        assert ws('ide', WS_IDE_DRY_RUN='1', WS_ACTIVE=str(instance.robots_sim))[1] == \
            'code <home>/ws/robots/robots-sim/robots-sim.code-workspace\n'

    def it_opens_nothing_without_the_file_and_names_its_template(ws, instance):
        template = instance.ws / 'templates' / 'workspace'
        template.mkdir(parents=True)
        (template / '{{name}}.code-workspace@autoproj').write_text('{}\n')
        (template / '{{name}}.code-workspace@packages').write_text('{}\n')
        assert ws('ide', 'renderer', WS_IDE_DRY_RUN='1') == (
            2, '', 'ws ide: no ~/ws/renderer/renderer.code-workspace: `ws workspace new` copies it from '
                   '~/ws/templates/workspace/{{name}}.code-workspace@packages; copy that file there by hand, '
                   'its {{...}} placeholders filled in\n')

    def it_says_when_no_template_has_the_file(ws, instance):
        code, out, err = ws('-C', str(instance.ws), 'ide', WS_IDE_DRY_RUN='1')
        assert (code, out) == (2, '')
        assert err.startswith("ws ide: no ~/ws/hub-1.code-workspace, and no template has one for the kind 'instance'")

    def it_names_the_file_the_root_has_under_another_name(ws, instance):
        (instance.ws / 'ws.code-workspace').write_text('{}\n')
        assert ws('-C', str(instance.ws), 'ide', WS_IDE_DRY_RUN='1') == (
            2, '', 'ws ide: no ~/ws/hub-1.code-workspace; its root has ws.code-workspace: open it with '
                   '`code ~/ws/ws.code-workspace`\n')

    def it_names_the_template_ws_workspace_new_reads(ws, instance):
        """The instance's, even for an isolated workspace or one with a templates/workspace/ of its own."""
        template = instance.ws / 'templates' / 'workspace'
        template.mkdir(parents=True)
        (template / '{{name}}.code-workspace').write_text('{}\n')
        (template / '{{name}}.code-workspace.bak').write_text('{}\n')
        own = instance.renderer / 'templates' / 'workspace'
        own.mkdir(parents=True)
        (own / 'README.md').write_text('# own\n')
        write_config(instance.renderer / '.ws' / 'config',
                     '[workspace]\n\tname = renderer\n\tkind = packages\n\tisolated = true\n')
        code, _, err = ws('ide', 'renderer', WS_IDE_DRY_RUN='1')
        assert code == 2 and 'copies it from ~/ws/templates/workspace/{{name}}.code-workspace;' in err

    def it_names_a_missing_file_before_a_missing_code(ws, instance):
        code, _, err = ws('ide', 'renderer')
        assert code == 2 and err.startswith('ws ide: no ~/ws/renderer/renderer.code-workspace')

    def it_names_an_unknown_workspace(ws):
        assert ws('ide', 'nope', WS_IDE_DRY_RUN='1') == (2, '', "ws ide: no workspace 'nope' (see: ws ls)\n")


def bin_ws(instance, *args, bin=TOOL / 'bin' / 'ws', **environ):
    env = {'HOME': str(instance.home), 'PATH': '/usr/bin:/bin', **environ}
    return subprocess.run([sys.executable, str(bin), *args], env=env, cwd=str(instance.home),
                          capture_output=True, text=True)


def describe_exec():
    def it_runs_the_command_in_the_workspaces_environment(instance):
        (instance.robots_sim / 'env.sh').write_text('export LOADED=yes\n')
        done = bin_ws(instance, 'exec', 'robots-sim', 'sh', '-c', 'echo "$LOADED $WS_NAME $WS_ROOT $WS_ACTIVE [$X]"',
                      AUTOPROJ_CURRENT_ROOT='/elsewhere', WS_ACTIVE='/elsewhere', X='kept')
        root = instance.robots_sim
        assert done.stdout == f'yes robots-sim {root} {root} [kept]\n'

    def it_keeps_the_commands_exit_status_and_arguments(instance):
        assert bin_ws(instance, 'exec', 'renderer', 'sh', '-c', 'exit 7').returncode == 7
        assert bin_ws(instance, 'exec', 'renderer', 'printf', '%s|', 'a b', 'c').stdout == 'a b|c|'

    def it_refuses_an_autoproj_workspace_without_env_sh(instance):
        done = bin_ws(instance, 'exec', 'robots-sim', 'true')
        assert done.returncode == 1 and 'env.sh is missing' in done.stderr

    def it_lets_bash_report_a_command_it_cannot_run_and_run_a_script_without_a_shebang(instance, tmp_path):
        done = bin_ws(instance, 'exec', 'renderer', '/etc/passwd')
        assert done.returncode == 126 and 'Permission denied' in done.stderr and 'Traceback' not in done.stderr
        script = tmp_path / 'plain'
        script.write_text('echo "ran in $WS_NAME"\n')
        script.chmod(0o755)
        assert bin_ws(instance, 'exec', 'renderer', str(script)).stdout == 'ran in renderer\n'
        assert bin_ws(instance, 'exec', 'renderer', 'no-such-command').returncode == 127

    def it_says_what_is_missing(instance):
        assert bin_ws(instance, 'exec', 'renderer').stderr == 'ws exec: no command (e.g. ws exec renderer make)\n'
        assert bin_ws(instance, 'exec', 'nope', 'true').returncode == 2


def probe_tool(tmp_path):
    """A copy of this checkout's code with one more bash command, ws-probe, that prints the variables it gets."""
    tool = tmp_path / 'tool'
    shutil.copytree(TOOL / 'lib', tool / 'lib', ignore=shutil.ignore_patterns('__pycache__'))
    shutil.copytree(TOOL / 'bin', tool / 'bin')
    script = tool / 'lib' / 'ws' / 'ws-probe'
    script.write_text('#!/usr/bin/env bash\n# ws: a probe\necho "$WS_COMMAND $WS_TARGET $WS_HOME $WS_TOOL $*"\n')
    script.chmod(0o755)
    return tool


def describe_unported_commands():
    def it_runs_a_bash_command_with_the_variables_it_had_before(instance, tmp_path):
        tool = probe_tool(tmp_path)
        done = bin_ws(instance, '-C', 'renderer', 'probe', 'a', bin=tool / 'bin' / 'ws')
        assert done.stdout == f'probe {instance.renderer} {instance.ws} {tool} a\n'

    def it_takes_the_tool_from_its_own_place_not_from_an_inherited_ws_tool(instance, tmp_path):
        tool = probe_tool(tmp_path)
        done = bin_ws(instance, 'probe', bin=tool / 'bin' / 'ws', WS_TOOL=str(tmp_path / 'deleted-sandbox'))
        assert done.returncode == 0 and done.stdout == f'probe  {instance.ws} {tool} \n'  # no -C, no arguments


def describe_a_stale_ws_tool():
    """The bash files a command or a report sources directly take the package from their own place too."""

    def it_is_ignored_by_common_sh_and_workbench_sh(tmp_path):
        for script in ('lib/ws/common.sh', 'scripts/lib/workbench.sh'):
            done = subprocess.run(['bash', '-c', f'. "{TOOL / script}" >/dev/null 2>&1; echo "$WS_TOOL"'],
                                  env={'HOME': str(tmp_path), 'PATH': '/usr/bin:/bin',
                                       'WS_TOOL': str(tmp_path / 'deleted-sandbox')},
                                  capture_output=True, text=True)
            assert done.stdout == f'{TOOL}\n', script

    def it_is_ignored_by_a_bash_command_run_directly(tmp_path):
        done = subprocess.run([str(TOOL / 'lib' / 'ws' / 'ws-workspace'), '--help'],
                              env={'HOME': str(tmp_path), 'PATH': '/usr/bin:/bin',
                                   'WS_TOOL': str(tmp_path / 'deleted-sandbox')}, capture_output=True, text=True)
        assert done.returncode == 0 and 'No such file' not in done.stderr


def describe_ci_without_its_checkout():
    def it_says_what_is_missing_instead_of_a_traceback(instance, tmp_path, capsys):
        from ws.commands import ci
        assert ci.main(instance.context(tool=tmp_path / 'wheel'), []) == 1
        assert 'ci/run is missing: ws must run from its clone' in capsys.readouterr().err
