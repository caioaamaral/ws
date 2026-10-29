"""The Claude Code settings ws writes for claude-metrics' telemetry: the OpenTelemetry variables in the user's settings,
and the receiver's user service.

Claude Code takes these variables only from the user's settings or the environment (a project's settings may turn
telemetry off, never on), so they go in `~/.claude/settings.json`, written through a link to its target; the receiver,
`claude-metrics otel`, keeps only the ws sessions' events. The allow rules every workspace's settings hold are still
`common.sh`'s `ws_settings`, whose `WS_ENV` must stay this ENV.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from ..context import Context

ENV = {'CLAUDE_CODE_ENABLE_TELEMETRY': '1', 'OTEL_LOGS_EXPORTER': 'otlp', 'OTEL_EXPORTER_OTLP_PROTOCOL': 'http/json',
       'OTEL_EXPORTER_OTLP_ENDPOINT': 'http://127.0.0.1:4318', 'OTEL_METRICS_EXPORTER': 'none'}
UNIT = 'claude-metrics-otel.service'
OFF = ('0', 'false', 'no', 'off', '')


class SettingsError(Exception):
    """The user's settings file is not a JSON object with an env object: nothing was written."""


def user_settings(context: Context) -> Path:
    return Path(context.environ.get('CLAUDE_CONFIG_DIR') or context.user_home / '.claude') / 'settings.json'


def read(path: Path) -> dict | None:
    """A settings file as an object; None when it is missing."""
    if not os.path.exists(path):
        return None
    try:
        settings = json.loads(Path(path).read_text())
    except (OSError, ValueError) as error:
        raise SettingsError(str(error)) from error
    if not isinstance(settings, dict):
        raise SettingsError('not a JSON object')
    return settings


def write(path: Path, settings: dict, mode: int) -> None:
    """Writes through a link to its target, atomic, keeping the file's mode (mode for a new file)."""
    real = Path(os.path.realpath(path))
    if real.is_symlink():
        raise SettingsError('a link that loops')  # replaced by a file, it would cut the link the user made
    real.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=real.parent, prefix='.settings.')
    with os.fdopen(fd, 'w') as out:
        out.write(json.dumps(settings, indent=2, ensure_ascii=False) + '\n')
    os.chmod(temporary, real.stat().st_mode & 0o777 if real.exists() else mode)
    os.replace(temporary, real)


def is_off(value) -> bool:
    return value is not None and str(value).strip().lower() in OFF


def claude_turns_off(context: Context) -> bool:
    """Whether the user's Claude Code settings turn telemetry off (CLAUDE_CODE_ENABLE_TELEMETRY 0, false, no, off or
    empty): one of the two ways it is off, with metrics.telemetry false."""
    try:
        settings = read(user_settings(context)) or {}
    except SettingsError:
        return False
    env = settings.get('env')
    return isinstance(env, dict) and is_off(env.get('CLAUDE_CODE_ENABLE_TELEMETRY'))


def _env(settings: dict) -> dict:
    env = settings.setdefault('env', {})
    if not isinstance(env, dict):
        raise SettingsError('its env is not an object')
    return env


def add_telemetry(context: Context) -> dict[str, str]:
    """Adds the variables of ENV the user's settings lack, keeping every value there, none when they turn telemetry
    off; returns what it added."""
    path = user_settings(context)
    settings = read(path) or {}
    env = _env(settings)
    if is_off(env.get('CLAUDE_CODE_ENABLE_TELEMETRY')):
        return {}
    added = {key: value for key, value in ENV.items() if key not in env}
    if added:
        env.update(added)
        write(path, settings, 0o600)
    return added


def remove_telemetry(context: Context) -> list[str]:
    """Takes out of the user's settings the variables of ENV that still hold ws's value, leaving those the user
    changed; returns the keys it took out."""
    path = user_settings(context)
    settings = read(path)
    if settings is None:
        return []
    env = _env(settings)
    removed = [key for key, value in ENV.items() if env.get(key) == value]
    if removed:
        for key in removed:
            del env[key]
        if not env:
            del settings['env']
        write(path, settings, 0o600)
    return removed


def _command(context: Context) -> str:
    return context.environ.get('WS_SYSTEMCTL') or 'systemctl'


def systemctl_found(context: Context) -> bool:
    return shutil.which(_command(context), path=context.environ.get('PATH')) is not None


def _run(context: Context, *args: str) -> tuple[int, str]:
    try:
        out = subprocess.run([_command(context), '--user', *args], capture_output=True, text=True,
                             env=context.environ or None)
    except OSError:
        return 127, ''
    return out.returncode, out.stdout


def systemctl(context: Context, *args: str) -> bool:
    """`systemctl --user <args>` (WS_SYSTEMCTL in the checks), quiet: whether it succeeded."""
    return _run(context, *args)[0] == 0


def unit_file(context: Context) -> Path:
    return context.tool / 'lib' / 'claude_metrics' / UNIT


def start_receiver(context: Context) -> bool:
    """Links the receiver's unit, enables it and restarts it, so a receiver already running gets this checkout's code."""
    return (systemctl(context, 'link', str(unit_file(context))) and systemctl(context, 'enable', UNIT)
            and systemctl(context, 'restart', UNIT))


def receiver_set_up(context: Context) -> bool:
    """Enabled, running, or only linked: `is-enabled` exits 1 for a unit linked but not enabled, and says `linked`."""
    code, state = _run(context, 'is-enabled', UNIT)
    return code == 0 or state.strip() in ('linked', 'linked-runtime', 'disabled') or \
        systemctl(context, 'is-active', '--quiet', UNIT)


def stop_receiver(context: Context) -> bool:
    """Disables and stops the receiver (its recorded data kept)."""
    return systemctl(context, 'disable', '--now', UNIT)
