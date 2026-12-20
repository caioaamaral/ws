"""Whether the ws inbox can start as the channel plugin `ws-inbox@ws`, which Claude Code loads with no question.

Claude Code takes a channel without asking only from a plugin on its allowlist. The user puts this one there, once per
machine, in Claude Code's managed settings, which only root writes: ws reads that file and says how to make it
(`ws bootstrap`), and never writes it. Until then the inbox starts as a development channel, confirmed at each start.
"""
from __future__ import annotations

import json
from pathlib import Path

from ..context import Context
from . import settings

PLUGIN = 'ws-inbox'
MARKETPLACE = 'ws'
ID = f'{PLUGIN}@{MARKETPLACE}'
MANAGED = '/etc/claude-code/managed-settings.json'
KEYS = {'channelsEnabled': True, 'allowedChannelPlugins': [{'marketplace': MARKETPLACE, 'plugin': PLUGIN}]}


def managed_file(context: Context) -> Path:
    return Path(context.environ.get('WS_MANAGED_SETTINGS') or MANAGED)


def _read(path: Path) -> dict:
    try:
        return settings.read(path) or {}
    except settings.SettingsError:
        return {}


def allowed(context: Context) -> bool:
    """The managed settings turn channels on and list the plugin, as an object or as `<plugin>@<marketplace>`."""
    managed = _read(managed_file(context))
    listed = managed.get('allowedChannelPlugins')
    return managed.get('channelsEnabled') is True and isinstance(listed, list) and any(
        entry == ID or (isinstance(entry, dict) and entry.get('plugin') == PLUGIN
                        and entry.get('marketplace') == MARKETPLACE) for entry in listed)


def enabled(context: Context, root: Path | None = None) -> bool:
    """The plugin is on in the user's settings, or in the workspace's, which win (local over project)."""
    files = [settings.user_settings(context)]
    if root is not None:
        files += [Path(root) / '.claude' / name for name in ('settings.json', 'settings.local.json')]
    on = False
    for path in files:
        plugins = _read(path).get('enabledPlugins')
        if isinstance(plugins, dict) and ID in plugins:
            on = plugins[ID] is True
    return on


def ready(context: Context, root: Path) -> bool:
    return allowed(context) and enabled(context, root)


def steps(context: Context) -> list[str]:
    """What ws bootstrap says: that the inbox starts with no question, or the steps left for that."""
    has_file, has_plugin = allowed(context), enabled(context)
    if has_file and has_plugin:
        return [f'  ok      the plugin {ID}, allowed in {managed_file(context)}: no question at a session\'s start']
    path = managed_file(context)
    said = ['  note    Claude Code asks to confirm "Loading development channels" at each start of a session with its',
            '          inbox. Optional, to start with no question (ws never does it by itself):']
    if not has_plugin:
        said.append(f'            claude plugin install {ID} --scope user')
    if not has_file:
        keys = json.dumps(KEYS)
        if path.exists():
            said.append(f'            add to {path}, with sudo: {keys[1:-1]}')
        else:
            said += [f'            sudo mkdir -p {path.parent}',
                     f"            echo '{keys}' | sudo tee {path}"]
        said += [f'          {path} is policy for every Claude Code session of this machine, and allowedChannelPlugins',
                 "          replaces Anthropic's own list of channel plugins: add to it any of those you use."]
    return said
