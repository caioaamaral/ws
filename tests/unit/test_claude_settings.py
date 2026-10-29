"""ws.claude.settings: the allow rules of a workspace's settings (workspace_settings) and the checks of the ci job
settings (check); the telemetry part is specified in tests/integration/test_config_apply.py."""
import json
import os
import re
import stat

import pytest

from conftest import TOOL
from ws.claude import settings


def settings_of(root):
    return json.loads((root / '.claude' / 'settings.json').read_text())


def describe_workspace_settings():
    def it_adds_the_rules_to_a_new_file_readable_by_all(instance):
        context = instance.context()
        assert settings.workspace_settings(context, instance.renderer) == [
            '  add     ~/ws/renderer/.claude/settings.json: Bash(ws claude:*)']
        path = instance.renderer / '.claude' / 'settings.json'
        assert settings_of(instance.renderer) == {'permissions': {'allow': ['Bash(ws claude:*)']}}
        assert stat.S_IMODE(path.stat().st_mode) == 0o644
        assert settings.workspace_settings(context, instance.renderer) == ['  ok      ~/ws/renderer/.claude/settings.json']

    def it_takes_out_the_variables_an_older_ws_wrote_and_keeps_the_rest(instance):
        path = instance.renderer / '.claude' / 'settings.json'
        path.parent.mkdir()
        path.write_text(json.dumps({'permissions': {'allow': ['Bash(ws claude:*)', 'Read']},
                                    'env': {**settings.ENV, 'OTEL_LOGS_EXPORTER': 'mine', 'OTHER': '1'}}))
        path.chmod(0o600)
        assert settings.workspace_settings(instance.context(), instance.renderer) == [
            '  remove  ~/ws/renderer/.claude/settings.json: CLAUDE_CODE_ENABLE_TELEMETRY, OTEL_EXPORTER_OTLP_PROTOCOL, '
            "OTEL_EXPORTER_OTLP_ENDPOINT, OTEL_METRICS_EXPORTER (ignored in a project's settings)"]
        assert settings_of(instance.renderer) == {'permissions': {'allow': ['Bash(ws claude:*)', 'Read']},
                                                  'env': {'OTEL_LOGS_EXPORTER': 'mine', 'OTHER': '1'}}
        assert stat.S_IMODE(path.stat().st_mode) == 0o600

    def it_drops_an_env_left_empty_and_says_both(instance):
        path = instance.renderer / '.claude' / 'settings.json'
        path.parent.mkdir()
        path.write_text(json.dumps({'env': {'OTEL_METRICS_EXPORTER': 'none'}}))
        assert settings.workspace_settings(instance.context(), instance.renderer) == [
            '  add     ~/ws/renderer/.claude/settings.json: Bash(ws claude:*)',
            "  remove  ~/ws/renderer/.claude/settings.json: OTEL_METRICS_EXPORTER (ignored in a project's settings)"]
        assert 'env' not in settings_of(instance.renderer)

    def it_leaves_the_variables_where_the_workspace_turns_telemetry_off(instance):
        path = instance.renderer / '.claude' / 'settings.json'
        path.parent.mkdir()
        path.write_text(json.dumps({'permissions': {'allow': ['Bash(ws claude:*)']},
                                    'env': {**settings.ENV, 'CLAUDE_CODE_ENABLE_TELEMETRY': 'off'}}))
        assert settings.workspace_settings(instance.context(), instance.renderer) == [
            '  ok      ~/ws/renderer/.claude/settings.json']

    @pytest.mark.parametrize('text, why', [('[1]', 'not a JSON object'), ('{oops', 'not a JSON object'),
                                           ('{"permissions": []}', 'permissions.allow is not a list'),
                                           ('{"permissions": {"allow": "x"}}', 'permissions.allow is not a list')])
    def it_skips_a_file_of_another_shape(instance, text, why):
        path = instance.renderer / '.claude' / 'settings.json'
        path.parent.mkdir()
        path.write_text(text)
        assert settings.workspace_settings(instance.context(), instance.renderer) == [
            f'  skip    ~/ws/renderer/.claude/settings.json: {why}, left as it is']
        assert path.read_text() == text

    def it_writes_through_a_link(instance, tmp_path):
        real = tmp_path / 'real.json'
        real.write_text('{}')
        (instance.renderer / '.claude').mkdir()
        os.symlink(real, instance.renderer / '.claude' / 'settings.json')
        settings.workspace_settings(instance.context(), instance.renderer)
        assert (instance.renderer / '.claude' / 'settings.json').is_symlink()
        assert json.loads(real.read_text()) == {'permissions': {'allow': ['Bash(ws claude:*)']}}

    def it_keeps_the_rules_of_common_sh_equal():
        text = (TOOL / 'lib' / 'ws' / 'common.sh').read_text()
        listed = re.search(r'^WS_ALLOW_RULES=\((.*)\)$', text, re.M).group(1)
        assert re.findall(r"'([^']*)'", listed) == list(settings.ALLOW_RULES)


def hooks_json(plugin, hooks):
    (plugin / 'hooks').mkdir(parents=True)
    (plugin / 'hooks' / 'hooks.json').write_text(json.dumps({'hooks': hooks}))


def describe_check():
    def it_counts_what_it_checked_for_the_tooling_alone(tmp_path):
        hooks_json(tmp_path / 'plugin', {'Stop': [{'hooks': [{'command': 'ws claude scope --hook'}]}]})
        assert settings.check('', str(tmp_path / 'plugin'), str(TOOL), str(tmp_path)) == [
            ('ok', 'settings.json: 0 allow rules, 0 hooks checked'), ('ok', 'ws plugin hooks.json: 1 hooks checked')]

    def it_reports_a_wildcard_and_a_missing_program(tmp_path):
        root = tmp_path / 'ws'
        (root / '.claude').mkdir(parents=True)
        (root / '.claude' / 'settings.json').write_text(json.dumps({
            'permissions': {'allow': ['Bash(git * push)', 'Bash(ws claude:*)']},
            'hooks': {'PreToolUse': [{'hooks': [{'command': '[ -f x ] || exit 0; A=1 $CLAUDE_PROJECT_DIR/nope --x'}]}]}}))
        hooks_json(tmp_path / 'plugin', {})
        assert settings.check(str(root), str(tmp_path / 'plugin'), str(TOOL), str(tmp_path)) == [
            ('problem', 'wildcard before the rest of the command: Bash(git * push)'),
            ('problem', f'settings.json: PreToolUse hook: {root}/nope is missing or not executable'),
            ('ok', 'settings.json: 2 allow rules, 1 hooks checked'), ('ok', 'ws plugin hooks.json: 0 hooks checked')]

    def it_stops_at_a_settings_file_that_does_not_read(tmp_path):
        found = settings.check(str(tmp_path), str(tmp_path), str(TOOL), str(tmp_path))
        assert len(found) == 1 and found[0][0] == 'stop' and 'No such file' in found[0][1]

    def it_ends_with_a_hooks_json_that_does_not_read(tmp_path):
        assert settings.check('', str(tmp_path), str(TOOL), str(tmp_path))[-1] == (
            'problem', f'missing {tmp_path}/hooks/hooks.json')

    def it_passes_on_the_tools_own_plugin():
        found = settings.check('', str(TOOL / 'plugins' / 'ws'), str(TOOL), os.environ['HOME'])
        assert [tag for tag, _ in found] == ['ok', 'ok']


def describe_main():
    def it_exits_1_on_a_problem_and_prints_three_spaces_in(tmp_path, capsys, monkeypatch):
        monkeypatch.setenv('HOME', str(tmp_path))
        assert settings.main(['check', '', str(tmp_path), str(TOOL)]) == 1
        assert capsys.readouterr() == ('   settings.json: 0 allow rules, 0 hooks checked\n'
                                       f'   missing {tmp_path}/hooks/hooks.json\n', '')

    def it_prints_an_unreadable_settings_file_on_stderr(tmp_path, capsys, monkeypatch):
        monkeypatch.setenv('HOME', str(tmp_path))
        (tmp_path / '.claude').mkdir()
        (tmp_path / '.claude' / 'settings.json').write_text('{')
        assert settings.main(['check', str(tmp_path), str(tmp_path), str(TOOL)]) == 1
        out, err = capsys.readouterr()
        assert out == '' and err.startswith(f'   {tmp_path}/.claude/settings.json: Expecting')

    def it_refuses_another_use(capsys):
        assert settings.main(['nope']) == 2
