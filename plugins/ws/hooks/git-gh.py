#!/usr/bin/env python3
"""PreToolUse hook (Bash): git and gh commands the workspace allows, steers or leaves to the permission prompt.

- Steer: a command that combines cd and git is refused with a request for `git -C <dir> ...` (Claude Code prompts for
  cd plus git, and allow rules do not silence that); `gh -R <repo> <command>` is refused with a request for
  `gh <command> -R <repo>`, which the `gh pr list*`-style allow rules match.
- Allow: `git -C <dir> <read-only subcommand> ...`, with the subcommand right after the folder. An allow rule cannot
  say this: `Bash(git -C * status*)` also matches `git -C x -c core.fsmonitor=<command> status`, which runs the
  command, and Claude Code warns about such rules at every start. A compound command is allowed only if every part is
  such a git command or a plain filter.
- Anything else: no decision, Claude Code's own rules and prompts apply.

Why a hook: ~/ws/doc/adr/0001-git-permissions-hook.md. Test: test-git-gh.sh, next to this file.
"""

import json
import re
import shlex
import sys

READ_ONLY = {'status', 'log', 'show', 'diff', 'branch', 'rev-parse', 'remote', 'fetch'}
WRITING = {'--output', '-o', '--ext-diff', '--textconv', '--upload-pack', '--exec'}
BRANCH_CHANGES = {'-d', '-D', '-m', '-M', '-c', '-C', '-f', '-u', '--delete', '--move', '--copy', '--force',
                  '--set-upstream-to', '--unset-upstream', '--edit-description', '--track', '--no-track'}
FILTERS = {'head', 'tail', 'wc', 'grep', 'sort', 'uniq', 'cut', 'echo', 'true'}
OPERATORS = {'&&', '||', ';', '|'}

START = r'(?:^|&&|\|\||[;|(\n])\s*'
CD = re.compile(START + r'cd\s+("[^"]+"|\'[^\']+\'|[^\s;&|)]+)')
GIT = re.compile(START + r'(?:\S+=\S+\s+)*git\s')
GH_REPO_FIRST = re.compile(START + r'gh\s+(-R|--repo)\s+(\S+)\s+(\S+(?:\s+[a-z-]+)?)')


def refuse(message):
    print(message, file=sys.stderr)
    sys.exit(2)


def segments(command):
    """The simple commands of a command line, or None if it uses anything but &&, ||, ; and |."""
    if re.search(r'[`$<>\n(){}]', command):
        return None
    lexer = shlex.shlex(command, posix=True, punctuation_chars='&|;')
    lexer.whitespace_split = True
    try:
        tokens = list(lexer)
    except ValueError:
        return None
    parts, current = [], []
    for token in tokens:
        if token in OPERATORS:
            parts.append(current)
            current = []
        elif set(token) <= set('&|;'):
            return None
        else:
            current.append(token)
    return parts + [current]


def read_only_git(words):
    if len(words) < 4 or words[0] != 'git' or words[1] != '-C' or words[3] not in READ_ONLY:
        return False
    subcommand, options = words[3], words[4:]
    if any(option.split('=')[0] in WRITING for option in options):
        return False
    if subcommand == 'branch' and any(option.split('=')[0] in BRANCH_CHANGES for option in options):
        return False
    if subcommand == 'remote' and options not in (['-v'], ['--verbose']):
        return False
    return True


def shell_text(command):
    """The command without heredoc bodies and quoted strings: text there is data, not commands."""
    lines, end = [], None
    for line in command.split('\n'):
        if end is not None:
            if line.strip() == end:
                end = None
            continue
        lines.append(line)
        heredoc = re.search(r'<<-?\s*([\'"]?)(\w+)\1', line)
        if heredoc:
            end = heredoc.group(2)
    return re.sub(r'"(?:[^"\\]|\\.)*"|\'[^\']*\'', '""', '\n'.join(lines))


command = json.load(sys.stdin).get('tool_input', {}).get('command', '')
unquoted = shell_text(command)

cd = CD.search(unquoted)
if cd and GIT.search(unquoted):
    refuse(f'Blocked: a command that combines `cd` and `git` triggers a permission prompt that allow rules do not '
           f'silence. Do not cd: run each git command as `git -C {cd.group(1)} ...` from the current folder, and '
           f'give the other commands paths relative to the current folder.')
gh = GH_REPO_FIRST.search(unquoted)
if gh:
    refuse(f'Blocked: put the repository after the gh command, `gh {gh.group(3)} {gh.group(1)} {gh.group(2)} ...`: '
           f'the allow rules match `gh {gh.group(3)}...`, and a rule with a wildcard before the command would also '
           f'approve any option inserted there.')

parts = segments(command)
if parts and all(parts) and any(read_only_git(p) for p in parts) and \
        all(read_only_git(p) or p[0] in FILTERS for p in parts):
    print(json.dumps({'hookSpecificOutput': {
        'hookEventName': 'PreToolUse', 'permissionDecision': 'allow',
        'permissionDecisionReason': 'read-only git -C command (hooks/git-gh.py of the ws plugin)'}}))
