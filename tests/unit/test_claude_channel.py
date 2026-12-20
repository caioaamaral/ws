"""ws.claude.channel and the plugin ws-inbox: when the inbox starts as the allowed plugin, what ws bootstrap says
otherwise, and which Claude Code the plugin's server runs the inbox for."""
import importlib.util
import io
import json
import os
from pathlib import Path

import pytest

from ws.claude import channel, inbox
from ws.claude.place import Place
from ws.context import Context

PLUGINS = Path(__file__).resolve().parents[2] / 'plugins'


@pytest.fixture
def place(tmp_path):
    root = tmp_path / 'robots-sim'
    (root / '.ws').mkdir(parents=True)
    (root / '.claude').mkdir()
    (root / '.ws' / 'config').write_text('[workspace]\n\tname = robots-sim\n')
    (tmp_path / 'home' / '.claude').mkdir(parents=True)
    environ = {'HOME': str(tmp_path / 'home'), 'WS_MANAGED_SETTINGS': str(tmp_path / 'managed.json')}
    return Place(Context.from_environ(environ, target=str(root)), root)


def allow(place, settings=channel.KEYS):
    channel.managed_file(place.context).write_text(settings if isinstance(settings, str) else json.dumps(settings))


def enable(folder, on=True, name='settings.json'):
    (folder / '.claude' / name).write_text(json.dumps({'enabledPlugins': {channel.ID: on}}))


def describe_channel_args():
    def it_starts_the_allowed_plugin_with_no_development_flag(place):
        allow(place)
        enable(place.home)
        argv, environ = inbox.channel_args(place, 's-1')
        assert argv == ['--channels', 'plugin:ws-inbox@ws']
        assert environ == {'MCP_PROTOCOL_NEGOTIATION': 'legacy', 'WS_INBOX_SESSION': 's-1',
                           'WS_INBOX_ROOT': str(place.root), 'WS_INBOX_CLAUDE': str(os.getpid())}

    @pytest.mark.parametrize('missing', ['file', 'plugin'])
    def it_keeps_the_development_flag_while_a_step_is_missing(place, missing):
        if missing == 'file':
            enable(place.home)
        else:
            allow(place)
        argv, environ = inbox.channel_args(place, 's-1')
        assert argv[0] == '--mcp-config' and argv[2:] == ['--dangerously-load-development-channels', 'server:ws-inbox']
        assert environ == {'MCP_PROTOCOL_NEGOTIATION': 'legacy'}


def describe_allowed():
    @pytest.mark.parametrize('settings, expected', [
        (channel.KEYS, True),
        ({'channelsEnabled': True, 'allowedChannelPlugins': ['other@x', 'ws-inbox@ws']}, True),
        ({'allowedChannelPlugins': ['ws-inbox@ws']}, False),
        ({'channelsEnabled': True, 'allowedChannelPlugins': [{'marketplace': 'x', 'plugin': 'ws-inbox'}]}, False),
        ({'channelsEnabled': True}, False), ('{"channelsEnabled": ', False), ('[]', False)])
    def it_needs_channels_on_and_the_plugin_listed(place, settings, expected):
        allow(place, settings)
        assert channel.allowed(place.context) is expected


def describe_enabled():
    def it_lets_the_workspace_win_over_the_user(place):
        assert not channel.enabled(place.context, place.root)
        enable(place.root)
        assert channel.enabled(place.context, place.root) and not channel.enabled(place.context)
        enable(place.home)
        enable(place.root, False, 'settings.local.json')
        assert not channel.enabled(place.context, place.root)


def describe_steps():
    def it_gives_the_steps_and_says_the_list_replaces_anthropics(place):
        said = '\n'.join(channel.steps(place.context))
        assert 'claude plugin install ws-inbox@ws --scope user' in said and f'| sudo tee {place.root.parent}' in said
        assert json.dumps(channel.KEYS) in said and "replaces Anthropic's own list of channel plugins" in said
        assert not channel.managed_file(place.context).exists()

    def it_never_writes_over_a_file_that_is_there(place):
        allow(place, {'model': 'opus'})
        said = '\n'.join(channel.steps(place.context))
        assert 'sudo tee' not in said and 'add to' in said and '"allowedChannelPlugins"' in said

    def it_has_no_step_left_once_both_are_done(place):
        allow(place)
        enable(place.home)
        [line] = channel.steps(place.context)
        assert line.startswith('  ok ')


def describe_the_plugin():
    @pytest.fixture
    def server():
        spec = importlib.util.spec_from_file_location('ws_inbox_server', PLUGINS / 'ws-inbox' / 'server.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def it_is_named_as_ws_and_the_managed_settings_name_it():
        manifest = json.loads((PLUGINS / 'ws-inbox' / '.claude-plugin' / 'plugin.json').read_text())
        marketplace = json.loads((PLUGINS / '.claude-plugin' / 'marketplace.json').read_text())
        assert (manifest['name'], marketplace['name']) == (channel.PLUGIN, channel.MARKETPLACE)
        assert channel.PLUGIN in [plugin['name'] for plugin in marketplace['plugins']]
        assert [c['server'] for c in manifest['channels']] == list(manifest['mcpServers']) == [inbox.CHANNEL]

    def it_runs_the_inbox_for_the_claude_code_ws_became_only(place, server):
        allow(place)
        enable(place.home)
        environ = {'WS_TOOL': '/tool', **inbox.channel_args(place, 's-1')[1]}
        assert server.inbox(environ, os.getpid()) == ['/tool/bin/ws', '-C', str(place.root), 'claude', 'inbox', 's-1']
        # a Claude Code started inside the session inherits the environment, not the process
        assert server.inbox(environ, os.getpid() + 1) is None
        assert server.inbox({'WS_TOOL': '/tool'}, os.getpid()) is None

    def it_idles_elsewhere_declaring_no_channel(server):
        said = io.StringIO()
        server.idle(io.StringIO('{"id": 0, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}}\n'
                                'not json\n[1]\n{"method": "notifications/initialized"}\n{"id": 1, "method": "ping"}\n'
                                '{"id": 2, "method": "tools/list"}\n'), said)
        first, ping, other = map(json.loads, said.getvalue().splitlines())
        assert first['result']['capabilities'] == {} and first['result']['protocolVersion'] == '2025-06-18'
        assert ping['result'] == {} and other['error']['code'] == -32601
