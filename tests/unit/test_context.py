"""ws.context: what one run knows from its environment."""
from pathlib import Path

from ws.context import TOOL, Context


def describe_from_environ():
    def it_takes_the_tool_from_this_checkout_whatever_ws_tool_says(tmp_path):
        context = Context.from_environ({'HOME': str(tmp_path), 'WS_TOOL': str(tmp_path / 'deleted-sandbox')})
        assert context.tool == TOOL and (TOOL / 'lib' / 'ws' / 'cli.py').is_file()

    def it_takes_a_made_up_checkout_only_when_a_spec_gives_one(tmp_path):
        assert Context.from_environ({'HOME': str(tmp_path)}, tool=tmp_path / 'tool').tool == tmp_path / 'tool'

    def it_finds_the_folders_from_home_and_the_xdg_variables(tmp_path):
        context = Context.from_environ({'HOME': str(tmp_path), 'XDG_CONFIG_HOME': str(tmp_path / 'cfg')})
        assert context.home == tmp_path / 'ws' and context.global_config == tmp_path / 'cfg' / 'ws' / 'config'
        assert context.data == tmp_path / '.local' / 'share' / 'ws'
        assert Context.from_environ({'HOME': str(tmp_path), 'WS_HOME': '/w'}).home == Path('/w')
