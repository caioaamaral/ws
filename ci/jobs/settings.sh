#!/usr/bin/env bash
# The workspace's .claude/settings.json: valid JSON, every hook command exists and is executable, and no allow rule
# has a wildcard before the rest of the command (it would also approve options inserted there: ADR 0001, the git
# permissions hook). The ws plugin's hooks/hooks.json: valid JSON, every hook command exists and is executable.
set -uo pipefail
python3 - "$WS_ROOT" "$WS_TOOL/plugins/ws" "$WS_TOOL" <<'PY'
import json, os, re, shlex, shutil, sys
root, plugin, tool = sys.argv[1:]
status = 0
TOOL_COMMANDS = ('ws', 'claude-metrics')  # the hooks run them from PATH, which uv's install fills


def check_hooks(hooks, where, env):
    global status
    count = 0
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
                        print(f'   {where}: {event} hook: {program} is missing or not executable')
                        status = 1
                    program = next(word for word in words[words.index(program) + 1:] if not word.startswith('--'))
                if program in TOOL_COMMANDS:  # ws and claude-metrics on PATH: check the tool under test
                    program = os.path.join(tool, 'bin', program)
                elif '/' not in program:
                    program = shutil.which(program) or program
                if not (os.path.isfile(program) and os.access(program, os.X_OK)):
                    print(f'   {where}: {event} hook: {program} is missing or not executable')
                    status = 1
    return count


settings_path = os.path.join(root, '.claude/settings.json')
try:
    settings = json.load(open(settings_path)) if root else {}  # --tooling: no workspace, only the plugin's hooks
except (OSError, ValueError) as error:
    sys.exit(f'   {settings_path}: {error}')
for rule in settings.get('permissions', {}).get('allow', []):
    match = re.fullmatch(r'Bash\((.*)\)', rule)
    if match and re.search(r'\*\s*\S', match.group(1)):
        print(f'   wildcard before the rest of the command: {rule}')
        status = 1
env = {'CLAUDE_PROJECT_DIR': root, 'HOME': os.environ['HOME']}
count = check_hooks(settings.get('hooks', {}), 'settings.json', env)
print(f"   settings.json: {len(settings.get('permissions', {}).get('allow', []))} allow rules, {count} hooks checked")

hooks_path = os.path.join(plugin, 'hooks/hooks.json')
try:
    hooks = json.load(open(hooks_path)).get('hooks', {})
except OSError:
    print(f'   missing {hooks_path}')
    sys.exit(1)
except ValueError as error:
    print(f'   {hooks_path}: {error}')
    sys.exit(1)
count = check_hooks(hooks, 'ws plugin hooks.json', dict(env, CLAUDE_PLUGIN_ROOT=plugin))
print(f'   ws plugin hooks.json: {count} hooks checked')
sys.exit(status)
PY
