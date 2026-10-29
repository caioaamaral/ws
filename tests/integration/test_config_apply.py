"""`ws config` applying metrics.telemetry (ws.apply, ws.claude.settings): the variables in the user's Claude Code
settings and the receiver's user service, through a fake systemctl that records its calls."""
import json
import os
import re
import stat

import pytest

from conftest import TOOL
from ws import cli
from ws.claude import settings


@pytest.fixture
def machine(instance, tmp_path, monkeypatch, capsys):
    """The made-up user's machine: `run(*args)` gives (exit code, stdout, stderr); `calls()` systemctl's calls;
    `enabled` the file whose presence says the receiver is set up, `linked` one that says it is linked only."""
    log, enabled, linked = tmp_path / 'systemctl.log', tmp_path / 'enabled', tmp_path / 'linked'
    fake = tmp_path / 'systemctl'
    fake.write_text(f'#!/bin/sh\necho "$*" >>{log}\n'
                    f'case "$*" in *is-enabled*) [ -e {linked} ] && {{ echo linked; exit 1; }} ;; esac\n'
                    f'case "$*" in *is-enabled*|*is-active*) [ -e {enabled} ] || exit 3 ;; esac\n')
    fake.chmod(0o755)
    for name, value in {'HOME': str(instance.home), 'PATH': '/usr/bin:/bin', 'WS_SYSTEMCTL': str(fake)}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.chdir('/')

    class Machine:
        home = instance.home
        user_settings = instance.home / '.claude' / 'settings.json'
        global_config = instance.home / '.config' / 'ws' / 'config'

        def run(self, *args):
            code = cli.main(list(args))
            out, err = capsys.readouterr()
            return code, out, err

        def calls(self):
            return log.read_text().splitlines() if log.exists() else []

        def key(self):
            match = re.search(r'telemetry = (\S+)', self.global_config.read_text()) if self.global_config.exists() \
                else None
            return match and match.group(1)

        def settings(self):
            return json.loads(self.user_settings.read_text())

        def write_settings(self, value):
            self.user_settings.parent.mkdir(parents=True, exist_ok=True)
            self.user_settings.write_text(json.dumps(value) if not isinstance(value, str) else value)

        enabled_file = enabled
        linked_file = linked
    return Machine()


def describe_metrics_telemetry_true():
    def it_adds_the_variables_through_a_link_keeping_the_rest_and_starts_the_receiver(machine, tmp_path):
        target = tmp_path / 'dotfiles' / 'settings.json'
        target.parent.mkdir()
        target.write_text('{"theme": "dark", "env": {"OTEL_LOGS_EXPORTER": "console"}}')
        target.chmod(0o640)
        machine.user_settings.parent.mkdir(parents=True)
        machine.user_settings.symlink_to(target)
        code, out, err = machine.run('config', '--global', 'metrics.telemetry', 'true')
        assert code == 0 and machine.user_settings.is_symlink()
        written = json.loads(target.read_text())
        assert written['theme'] == 'dark' and written['env']['OTEL_LOGS_EXPORTER'] == 'console'
        assert {key: written['env'][key] for key in settings.ENV if key != 'OTEL_LOGS_EXPORTER'} == \
            {key: value for key, value in settings.ENV.items() if key != 'OTEL_LOGS_EXPORTER'}
        assert stat.S_IMODE(target.stat().st_mode) == 0o640
        assert 'ws config: added to ~/.claude/settings.json' in err and 'env.  OTEL_METRICS_EXPORTER=none' in err
        assert 'OTEL_LOGS_EXPORTER=otlp' not in err
        assert machine.calls() == [f'--user link {TOOL}/lib/claude_metrics/{settings.UNIT}',
                                    f'--user enable {settings.UNIT}', f'--user restart {settings.UNIT}']
        assert out == f'  add     the user service {settings.UNIT}, running\n' and machine.key() == 'true'

    def it_sets_nothing_up_nor_writes_the_key_when_claude_codes_settings_turn_telemetry_off(machine):
        machine.write_settings({'env': {'CLAUDE_CODE_ENABLE_TELEMETRY': '0'}})
        code, out, err = machine.run('config', '--global', 'metrics.telemetry', 'yes')
        assert (code, out) == (1, '') and 'CLAUDE_CODE_ENABLE_TELEMETRY is off in ~/.claude/settings.json' in err
        assert machine.settings() == {'env': {'CLAUDE_CODE_ENABLE_TELEMETRY': '0'}} and machine.calls() == []
        assert machine.key() is None

    def it_keeps_a_link_that_loops(machine):
        machine.user_settings.parent.mkdir(parents=True)
        machine.user_settings.symlink_to('settings.json')
        code, _, err = machine.run('config', '--global', 'metrics.telemetry', 'true')
        assert code == 1 and 'nothing set up' in err and machine.user_settings.is_symlink() and machine.key() is None

    @pytest.mark.parametrize('text', ['[1]', '{"env": null}', 'not json'])
    def it_leaves_the_key_unwritten_when_the_settings_are_not_an_object_with_an_env_object(machine, text):
        machine.write_settings(text)
        code, out, err = machine.run('config', '--global', 'metrics.telemetry', 'true')
        assert code == 1 and out == '' and 'is not a JSON object with an env object: nothing set up' in err
        assert machine.user_settings.read_text() == text and machine.key() is None and machine.calls() == []

    def it_says_how_to_start_the_receiver_by_hand_when_systemctl_cannot(machine, monkeypatch):
        monkeypatch.setenv('WS_SYSTEMCTL', '/nonexistent/systemctl')
        code, out, _ = machine.run('config', '--global', 'metrics.telemetry', 'true')
        assert code == 0 and 'could not be started; by hand:' in out and f'enable --now {settings.UNIT}' in out
        assert machine.key() == 'true'


def describe_metrics_telemetry_false():
    def it_takes_out_the_variables_still_holding_ws_values_and_stops_the_receiver(machine):
        machine.write_settings({'theme': 'dark', 'env': {**settings.ENV, 'OTEL_LOGS_EXPORTER': 'console'}})
        machine.enabled_file.touch()
        code, out, _ = machine.run('config', '--global', 'metrics.telemetry', 'false')
        assert code == 0 and machine.key() == 'false'
        assert machine.settings() == {'theme': 'dark', 'env': {'OTEL_LOGS_EXPORTER': 'console'}}
        assert f'--user disable --now {settings.UNIT}' in machine.calls()
        assert out.splitlines() == [
            '  remove  ~/.claude/settings.json: CLAUDE_CODE_ENABLE_TELEMETRY, OTEL_EXPORTER_OTLP_PROTOCOL, '
            'OTEL_EXPORTER_OTLP_ENDPOINT, OTEL_METRICS_EXPORTER',
            f'  remove  the user service {settings.UNIT}: disabled and stopped, its data kept']

    def it_drops_an_env_left_empty_and_leaves_a_receiver_never_set_up(machine):
        machine.write_settings({'env': dict(settings.ENV)})
        code, out, _ = machine.run('config', '--global', 'metrics.telemetry', 'off')
        assert code == 0 and machine.settings() == {}
        assert f'the user service {settings.UNIT}: not set up' in out
        assert not any('disable' in call for call in machine.calls())

    def it_stops_a_receiver_linked_but_not_enabled(machine):
        machine.linked_file.touch()
        machine.run('config', '--global', 'metrics.telemetry', 'false')
        assert f'--user disable --now {settings.UNIT}' in machine.calls()

    def it_says_how_to_stop_the_receiver_by_hand_when_systemctl_is_missing(machine, monkeypatch):
        monkeypatch.setenv('WS_SYSTEMCTL', '/nonexistent/systemctl')
        code, out, _ = machine.run('config', '--global', 'metrics.telemetry', 'false')
        assert code == 0 and 'systemctl not found' in out and f'disable --now {settings.UNIT}' in out

    def it_says_so_when_no_variable_is_ws(machine):
        code, out, _ = machine.run('config', '--global', 'metrics.telemetry', 'false')
        assert code == 0 and "~/.claude/settings.json: no variable of ws's" in out
        assert not machine.user_settings.exists()


def describe_the_other_cases():
    def it_writes_the_file_alone_with_no_apply(machine):
        code, out, err = machine.run('config', '--global', '--no-apply', 'metrics.telemetry', 'true')
        assert (code, out, err) == (0, '', '') and machine.key() == 'true'
        assert not machine.user_settings.exists() and machine.calls() == []

    def it_leaves_both_when_the_key_is_unset(machine):
        machine.run('config', '--global', '--no-apply', 'metrics.telemetry', 'true')
        machine.write_settings({'env': dict(settings.ENV)})
        code, out, _ = machine.run('config', '--global', '--unset', 'metrics.telemetry')
        assert code == 0 and 'metrics.telemetry unset' in out
        assert machine.settings() == {'env': settings.ENV} and machine.calls() == []

    def it_changes_nothing_outside_when_the_key_cannot_be_written(machine):
        machine.global_config.parent.mkdir(parents=True)
        machine.global_config.write_text('[metrics]\n\ttelemetry = true\n\ttelemetry = true\n')
        machine.write_settings({'env': dict(settings.ENV)})
        machine.enabled_file.touch()
        code, _, _ = machine.run('config', '--global', 'metrics.telemetry', 'false')
        assert code == 5 and machine.settings() == {'env': settings.ENV}
        assert not any('disable' in call for call in machine.calls())

    def it_puts_the_key_back_when_the_step_of_an_unset_cannot_run(machine):
        machine.global_config.parent.mkdir(parents=True)
        text = '[metrics]\n\ttelemetry = false\n\ttelemetry = true\n'
        machine.global_config.write_text(text)
        machine.write_settings('not json')
        code, _, err = machine.run('config', '--global', '--unset', 'metrics.telemetry', 'true')
        assert code == 1 and 'left as it was' in err and machine.global_config.read_text() == text

    def it_removes_a_config_it_made_when_the_step_cannot_run(machine):
        machine.write_settings('[1]')
        assert machine.run('config', '--global', 'metrics.telemetry', 'true')[0] == 1
        assert not machine.global_config.exists()

    def it_refuses_a_value_that_is_not_a_boolean(machine):
        code, _, err = machine.run('config', '--global', 'metrics.telemetry', 'sometimes')
        assert code == 1 and "takes true or false, not 'sometimes'" in err and machine.key() is None

    def it_applies_nothing_for_a_workspaces_key(machine, instance):
        code, out, _ = machine.run('-C', 'renderer', 'config', 'metrics.telemetry', 'false')
        assert (code, out) == (0, '') and machine.calls() == []
        assert 'telemetry = false' in (instance.renderer / '.ws' / 'config').read_text()

    def it_keeps_the_variables_of_common_sh_equal_to_ws_claude_settings():
        text = (TOOL / 'lib' / 'ws' / 'common.sh').read_text()
        listed = re.search(r'^WS_ENV=\(([^)]*)\)', text, re.M).group(1).split()
        assert dict(item.split('=', 1) for item in listed) == settings.ENV


def test_the_settings_keep_a_new_files_mode_private(machine):
    machine.run('config', '--global', 'metrics.telemetry', 'true')
    assert stat.S_IMODE(os.stat(machine.user_settings).st_mode) == 0o600
