"""The Claude Code settings ws writes: the allow rules every workspace's settings hold, the OpenTelemetry variables of
claude-metrics' telemetry in the user's settings and the receiver's user service; and the checks of a workspace's
settings and of the ws plugin's hooks (the ci job `settings`).

Claude Code takes the telemetry variables only from the user's settings or the environment (a project's settings may
turn telemetry off, never on), so they go in `~/.claude/settings.json`, written through a link to its target, and
`workspace_settings` takes them out of a workspace's settings, where an older ws wrote them; the receiver,
`claude-metrics otel`, keeps only the ws sessions' events. `common.sh` still holds a copy of ALLOW_RULES and ENV
(`WS_ALLOW_RULES`, `WS_ENV`), no command uses it any more; until it goes, it must stay equal to these.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
from pathlib import Path

from ..context import Context

ENV = {'CLAUDE_CODE_ENABLE_TELEMETRY': '1', 'OTEL_LOGS_EXPORTER': 'otlp', 'OTEL_EXPORTER_OTLP_PROTOCOL': 'http/json',
       'OTEL_EXPORTER_OTLP_ENDPOINT': 'http://127.0.0.1:4318', 'OTEL_METRICS_EXPORTER': 'none'}
UNIT = 'claude-metrics-otel.service'
OFF = ('0', 'false', 'no', 'off', '')
# The allow rules every workspace's .claude/settings.json holds, so that sessions run the ws commands their hooks ask
# for (`ws claude brief`, `scope`...) without a question in any permission mode.
ALLOW_RULES = ('Bash(ws claude:*)',)
# The programs the hooks run from PATH, which uv's install fills: checked in the tool under test.
TOOL_COMMANDS = ('ws', 'claude-metrics')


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


# --- a workspace's settings ---------------------------------------------------------------------------------------

def workspace_settings(context: Context, root: Path) -> list[str]:
    """Adds the ALLOW_RULES missing from the workspace's .claude/settings.json (a new file 0o644, a link written
    through), and takes out the variables of ENV an older ws wrote there with its values (ignored in a project's
    settings), unless the workspace turns telemetry off there; keeps the rest. Returns the lines to print: `ok`,
    `add`, `remove`, or `skip` for a file it leaves as it is."""
    path = Path(root) / '.claude' / 'settings.json'
    shown = str(path).replace(str(context.user_home), '~', 1)
    try:
        settings = read(path) or {}
    except SettingsError:
        return [f'  skip    {shown}: not a JSON object, left as it is']
    permissions = settings.setdefault('permissions', {})
    allow = permissions.setdefault('allow', []) if isinstance(permissions, dict) else None
    if not isinstance(allow, list):
        return [f'  skip    {shown}: permissions.allow is not a list, left as it is']
    missing = [rule for rule in ALLOW_RULES if rule not in allow]
    current = settings.get('env')
    current = current if isinstance(current, dict) else {}
    stale = [] if is_off(current.get('CLAUDE_CODE_ENABLE_TELEMETRY')) else \
        [key for key, value in ENV.items() if current.get(key) == value]
    if not missing and not stale:
        return [f'  ok      {shown}']
    allow.extend(missing)
    for key in stale:
        del current[key]
    if 'env' in settings and settings['env'] == {}:
        del settings['env']
    try:
        write(path, settings, 0o644)
    except SettingsError as error:
        return [f'  skip    {shown}: {error}, left as it is']
    lines = []
    if missing:
        lines.append(f'  add     {shown}: {", ".join(missing)}')
    if stale:
        lines.append(f'  remove  {shown}: {", ".join(stale)} (ignored in a project\'s settings)')
    return lines


# --- the checks of the ci job settings ----------------------------------------------------------------------------

def _check_hooks(hooks: dict, where: str, env: dict[str, str], tool: str, path: str | None) -> tuple[int, list[str]]:
    """The hook commands of a settings or hooks.json `hooks` object: each one's program exists and is executable.
    Returns how many hooks it read and the problems."""
    count, problems = 0, []
    for event, entries in hooks.items():
        for entry in entries:
            for hook in entry.get('hooks', []):
                count += 1
                command = hook.get('command', '')
                for name, value in env.items():
                    command = command.replace('${%s}' % name, value).replace('$' + name, value)
                # A guard before the program (`[ -f ... ] || exit 0; program ...`), and variables set for it
                # (`PATH=... ws ...`): check the program.
                words = shlex.split(command.split('; ')[-1])
                program = next(word for word in words if not re.match(r'[A-Za-z_][A-Za-z0-9_]*=', word))
                if os.path.basename(program) == 'run.sh':  # the plugin's launcher: check it, then what it runs
                    if not os.access(program, os.X_OK):
                        problems.append(f'{where}: {event} hook: {program} is missing or not executable')
                    program = next(word for word in words[words.index(program) + 1:] if not word.startswith('--'))
                if program in TOOL_COMMANDS:  # ws and claude-metrics on PATH: check the tool under test
                    program = os.path.join(tool, 'bin', program)
                elif '/' not in program:
                    program = shutil.which(program, path=path) or program
                if not (os.path.isfile(program) and os.access(program, os.X_OK)):
                    problems.append(f'{where}: {event} hook: {program} is missing or not executable')
    return count, problems


def check(root: str, plugin: str, tool: str, home: str, path: str | None = None) -> list[tuple[str, str]]:
    """The checks of a workspace's .claude/settings.json (none when root is empty: the tooling alone) and of the ws
    plugin's hooks/hooks.json: valid JSON, every hook command exists and is executable, and no allow rule has a
    wildcard before the rest of the command (it would also approve options inserted there: ADR 0001, the git
    permissions hook). path is the PATH hook programs are looked up in (None: this process's).

    Returns (tag, text) in order: `problem` for each problem, `ok` for what was checked, `stop` for a settings file
    that does not read, after which nothing is checked (a hooks.json that does not read is a problem, and the last)."""
    found: list[tuple[str, str]] = []
    settings_path = os.path.join(root, '.claude/settings.json')
    settings = {}
    if root:
        try:
            with open(settings_path) as source:
                settings = json.load(source)
        except (OSError, ValueError) as error:
            return [('stop', f'{settings_path}: {error}')]
    for rule in settings.get('permissions', {}).get('allow', []):
        match = re.fullmatch(r'Bash\((.*)\)', rule)
        if match and re.search(r'\*\s*\S', match.group(1)):
            found.append(('problem', f'wildcard before the rest of the command: {rule}'))
    env = {'CLAUDE_PROJECT_DIR': root, 'HOME': home}
    count, problems = _check_hooks(settings.get('hooks', {}), 'settings.json', env, tool, path)
    found += [('problem', problem) for problem in problems]
    found.append(('ok', f"settings.json: {len(settings.get('permissions', {}).get('allow', []))} allow rules, "
                        f'{count} hooks checked'))

    hooks_path = os.path.join(plugin, 'hooks/hooks.json')
    try:
        with open(hooks_path) as source:
            hooks = json.load(source).get('hooks', {})
    except OSError:
        return found + [('problem', f'missing {hooks_path}')]
    except ValueError as error:
        return found + [('problem', f'{hooks_path}: {error}')]
    count, problems = _check_hooks(hooks, 'ws plugin hooks.json', dict(env, CLAUDE_PLUGIN_ROOT=plugin), tool, path)
    found += [('problem', problem) for problem in problems]
    found.append(('ok', f'ws plugin hooks.json: {count} hooks checked'))
    return found


def main(argv: list[str]) -> int:
    """`python3 -m ws.claude.settings check <root> <plugin> <tool>`, run by the ci job settings: the problems and
    counts, three spaces in, exit 1 on a problem; a settings file that does not read on stderr."""
    import sys
    if argv[:1] != ['check'] or len(argv) != 4:
        print('usage: python3 -m ws.claude.settings check <root> <plugin> <tool>', file=sys.stderr)
        return 2
    status = 0
    for tag, text in check(*argv[1:], home=os.environ['HOME']):
        if tag == 'stop':
            print(f'   {text}', file=sys.stderr)
            return 1
        print(f'   {text}')
        status |= tag == 'problem'
    return status


if __name__ == '__main__':
    import sys
    sys.exit(main(sys.argv[1:]))
