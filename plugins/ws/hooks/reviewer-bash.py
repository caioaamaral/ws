#!/usr/bin/env python3
"""PreToolUse hook on Bash: the reviewer subagent (`ws:reviewer`) runs build, test and read-only commands only.

Claude Code cannot narrow Bash to some commands for one subagent: an agent's `tools:` names whole tools, and a plugin's
agents ignore the `hooks` and `permissionMode` fields. So this hook, shipped in the plugin's hooks.json, reads the
`agent_type` Claude Code adds to the event of a tool call made inside a subagent, and refuses (exit 2, the reason on
stderr) any command of the reviewer whose every part is not on the list below. Every other session and subagent
passes untouched. The list:

  - builds and tests: amake, autoproj build|test, colcon build|test|test-result, cmake, ctest, make, ninja, g++,
    gcc, c++, cc, clang++, clang, pytest, python[3] -m pytest|unittest, uv run ... (one of these), ws ci;
  - the task: ws task show|list, ws task inbox list, ws task review add|prepare;
  - git, read-only: diff, log, show, status, rev-parse, rev-list, merge-base, ls-files, ls-tree, blame, grep,
    cat-file, describe, name-rev, diff-tree, shortlog;
  - a test program it built: a path under a build/ folder or /tmp, or named test*;
  - reading: cat, head, tail, wc, grep, rg, ls, find (without -exec, -delete, -fprint), sort, uniq, cut, tr, diff,
    echo, printf, true, test, pwd, which, file, stat, nl, sed without -i, jq, cd;
  - wrapped in VAR=value, env, timeout, nice, time, or capsule [options];
  - the test command of a review worktree that `ws task review prepare` made (scratchpads/<package>/wt-review-*,
    known by the marker ws-review.json in its git folder, also when reached through a symbolic link): as a whole
    (`cd <its folder> && <it>` too), or each of its steps alone, run from the folder the marker records, wrapped or
    not (capsule, env...). The command comes from the subtask's `test` or the workspace manifest's, so a package of
    any kind is built and tested as declared, with no list of its tools here.

A command's folder starts at the event's cwd and follows each `cd` of the command line, so `cd <worktree> && npm test`
runs npm there when the marker records `npm test` there, and `npm test` from elsewhere is refused.

Refused whatever the command, but the test command a marker records: output redirections other than to /dev/null or another descriptor, command and
process substitution, and `bash -c`/`sh -c`, which could hide anything.
"""
import json
import os
import re
import shlex
import sys

AGENT = 'ws:reviewer'
SEPARATORS = {';', '&&', '||', '|', '&', '|&', '(', ')', ';;'}
HEREDOC = re.compile(r"<<(-?)\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\2")
READERS = {'cat', 'head', 'tail', 'wc', 'grep', 'rg', 'ls', 'sort', 'uniq', 'cut', 'tr', 'diff', 'echo', 'printf',
           'true', 'test', 'pwd', 'which', 'file', 'stat', 'nl', 'jq', 'cd', 'basename', 'dirname', 'realpath'}
BUILDERS = {'amake', 'cmake', 'ctest', 'make', 'ninja', 'g++', 'gcc', 'c++', 'cc', 'clang++', 'clang', 'pytest'}
GIT_READ = {'diff', 'log', 'show', 'status', 'rev-parse', 'rev-list', 'merge-base', 'ls-files', 'ls-tree', 'blame',
            'grep', 'cat-file', 'describe', 'name-rev', 'diff-tree', 'shortlog'}
CAPSULE_VALUE = {'--mem', '--swap', '--nice', '--fence', '--display', '--log', '--show'}
MARKER = 'ws-review.json'


def review_worktree(path):
    """(worktree root, its marker) when a folder lies in a review worktree `ws task review prepare` made: a folder
    scratchpads/<package>/wt-review-* whose .git file leads to a git folder holding the marker; else None. The path
    is resolved first, so a worktree reached through a link (~/ws/scratchpads/<workspace>/...) is found."""
    parts = os.path.realpath(path).split(os.sep)
    for n in range(2, len(parts)):
        if parts[n].startswith('wt-review-') and parts[n - 2] == 'scratchpads':
            top = os.sep.join(parts[:n + 1]) or os.sep
            try:
                with open(os.path.join(top, '.git')) as f:
                    text = f.read()
            except OSError:
                return None
            if not text.startswith('gitdir:'):
                return None
            admin = os.path.join(top, text[len('gitdir:'):].strip())
            try:
                with open(os.path.join(admin, MARKER)) as f:
                    return top, json.load(f)
            except (OSError, ValueError):
                return None
    return None


def without_heredocs(command):
    """The command without the bodies of its here-documents, which are text handed to a command, not commands."""
    out, ends = [], []
    for line in command.split('\n'):
        if ends:
            strip_tabs, word = ends[0]
            if (line.lstrip('\t') if strip_tabs else line) == word:
                ends.pop(0)
            continue
        out.append(line)
        ends = [(dash == '-', word) for dash, _, word in HEREDOC.findall(line)]
    return '\n'.join(out)


def unquoted(command):
    """The command with its quoted strings emptied, so a `>` inside a quoted argument is not a redirection."""
    return re.sub(r"'[^']*'|\"(?:[^\"\\]|\\.)*\"", "''", command)


def segments(command):
    lexer = shlex.shlex(command.replace('\n', ' ; '), posix=True, punctuation_chars=';&|()<>')
    lexer.whitespace_split = True
    words, out = [], []
    for token in lexer:
        if token in SEPARATORS:
            if words:
                out.append(words)
            words = []
        else:
            words.append(token)
    if words:
        out.append(words)
    return out


def unwrap(words):
    """Drops what only runs the real command: VAR=value, env, timeout, nice, time, capsule and their options."""
    while words:
        head = words[0]
        if '=' in head and head.split('=', 1)[0].isidentifier():
            words = words[1:]
        elif head in ('time', 'command'):
            words = words[1:]
        elif head == 'env':
            words = words[1:]
            while words and (words[0].startswith('-') or '=' in words[0]):
                words = words[1:]
        elif head == 'nice':
            words = words[1:]
            if words[:1] == ['-n']:
                words = words[2:]
            elif words and re.fullmatch(r'-\d+', words[0]):
                words = words[1:]
        elif head == 'timeout':
            words = words[1:]
            while words and words[0].startswith('-'):
                words = words[1:]
            words = words[1:]
        elif os.path.basename(head) == 'capsule':
            words = words[1:]
            while words and words[0].startswith('-'):
                words = words[2:] if words[0] in CAPSULE_VALUE else words[1:]
            if words[:1] == ['--']:
                words = words[1:]
        else:
            return words
    return words


def test_binary(path):
    """A test program the reviewer built: a path under a build/ folder or /tmp, or named test*."""
    if '/' not in path or path.endswith(('.sh', '.py')):
        return False
    parts = os.path.normpath(path).split(os.sep)
    return ('build' in parts[:-1] or path.startswith(('/tmp/', os.environ.get('TMPDIR') or '/tmp/'))
            or parts[-1].startswith('test'))


def python_tests(words):
    """python[3] -m pytest|unittest ..."""
    return len(words) > 2 and words[1] == '-m' and words[2] in ('pytest', 'unittest')


def allowed(words):
    """None when one simple command is on the list, else why not."""
    words = [w for w in words if w not in ('<', '<<', '<<-')]
    words = unwrap(words)
    if not words:
        return None
    name = os.path.basename(words[0])
    rest = words[1:]
    if name in READERS:
        return None
    if name == 'find':
        bad = [w for w in rest if w in ('-exec', '-execdir', '-delete', '-ok', '-okdir', '-fprint', '-fprintf', '-fls')]
        return f'find {bad[0]}' if bad else None
    if name == 'sed':
        return 'sed -i edits files' if any(w == '-i' or w.startswith(('-i', '--in-place')) for w in rest) else None
    if name in BUILDERS:
        return None
    if test_binary(words[0]):
        return None
    if re.fullmatch(r'python3?(\.\d+)?', name):
        return None if python_tests(words) else f'{name} other than -m pytest or -m unittest'
    if name == 'uv' and rest[:1] == ['run']:
        inner = rest[1:]
        while inner and inner[0].startswith('-'):
            inner = inner[2:] if inner[0] in ('--project', '--directory', '--extra', '--with', '--group',
                                              '--python', '-p') else inner[1:]
        return allowed(inner) if inner else 'uv run without a command'
    if name == 'autoproj':
        return None if rest[:1] in (['build'], ['test']) else 'autoproj other than build or test'
    if name == 'colcon':
        return None if rest[:1] in (['build'], ['test'], ['test-result']) else 'colcon other than build, test or ' \
                                                                              'test-result'
    if name == 'git':
        while rest[:1] == ['-C'] and len(rest) > 1:
            rest = rest[2:]
        while rest and rest[0] in ('--no-pager', '-P'):
            rest = rest[1:]
        if rest and rest[0] in GIT_READ and not any(w.startswith('--output') for w in rest):
            return None
        return f"git {rest[0] if rest else ''} (only reading: {', '.join(sorted(GIT_READ))})"
    if name == 'ws':
        while rest[:1] == ['-C'] and len(rest) > 1:
            rest = rest[2:]
        if rest[:1] == ['ci']:
            return None
        if rest[:1] == ['task'] and (rest[1:2] in (['show'], ['list']) or rest[1:3] in (
                ['inbox', 'list'], ['review', 'add'], ['review', 'prepare'])):
            return None
        return 'ws other than ci, task show|list, task inbox list, task review add|prepare'
    return name


def same(a, b):
    return ' '.join(a.split()) == ' '.join(b.split())


def markers(text, cwd):
    """The markers of the review worktrees a command line may act in: the one of its folder, and of every word that
    names a wt-review-* folder."""
    places = {cwd}
    try:
        places.update(os.path.join(cwd, os.path.expanduser(w)) for w in shlex.split(text) if 'wt-review-' in w)
    except ValueError:
        pass
    found = (review_worktree(place) for place in places)
    return [marker for marker in (f[1] for f in found if f) if isinstance(marker, dict)]


def bare(words):
    """The words without their redirections (`2>&1`, `> /dev/null`): the line's redirections are checked apart."""
    out, skip = [], False
    for word in words:
        if skip:
            skip = False
        elif word in ('>', '>>', '>&', '&>', '<', '<<'):
            if out and re.fullmatch(r'\d', out[-1]):
                out.pop()
            skip = True
        else:
            out.append(word)
    return out


def step(words, cwd, found):
    """True when one simple command, unwrapped, is a step of a marker's test command (its simple commands, unwrapped),
    run from the folder the marker records: a marker the command line names, or the one of the folder it runs in."""
    inner = unwrap(bare(words))
    here = review_worktree(cwd)
    for marker in found + ([here[1]] if here and isinstance(here[1], dict) else []):
        test = marker.get('test') or {}
        command, folder = test.get('command'), test.get('cwd')
        if not inner or not command or not folder or os.path.realpath(cwd) != os.path.realpath(folder):
            continue
        try:
            if inner in [unwrap(bare(w)) for w in segments(command)]:
                return True
        except ValueError:
            continue
    return False


def recorded(command, cwd):
    """True when the command is the test command a review worktree's marker records, as a whole: alone from its
    folder, after `cd <its folder> &&`, or through capsule [options] when it is one simple command."""
    text = ' '.join(command.split())
    places = {cwd}
    try:
        places.update(os.path.join(cwd, w) for w in shlex.split(text) if 'wt-review-' in w)
    except ValueError:
        return False
    for place in places:
        found = review_worktree(place)
        test = (found[1].get('test') or {}) if found else {}
        wanted, folder = test.get('command'), test.get('cwd')
        if not wanted or not folder:
            continue
        here = os.path.realpath(cwd) == os.path.realpath(folder)
        if same(text, f'cd {folder} && {wanted}') or (here and same(text, wanted)):
            return True
        lead = re.match(r'cd\s+(\S+)\s+&&\s+', text)
        if lead and same(text[lead.end():], wanted) and os.path.realpath(
                os.path.join(cwd, os.path.expanduser(lead.group(1)))) == os.path.realpath(folder):
            return True
        words = shlex.split(text)
        if here and words and os.path.basename(words[0]) == 'capsule' and not re.search(r'&&|\|\||;|\|', wanted):
            if same(shlex.join(unwrap(words)), shlex.join(shlex.split(wanted))):
                return True
    return False


def refusal(command, cwd=None):
    """None when the reviewer may run the command (from the folder `cwd`), else the reason."""
    text = without_heredocs(command).replace('\\\n', ' ')  # a line continued by a backslash is one line
    cwd = cwd or os.getcwd()
    if recorded(text, cwd):
        return None
    plain = unquoted(text)
    if '`' in plain or '$(' in plain or '<(' in plain or '>(' in plain:
        return 'command or process substitution'
    for match in re.finditer(r'(?:&|\d)?>>?\s*(&?[^\s;&|()<>]*)', plain):
        target = match.group(1)
        if target not in ('/dev/null',) and not re.fullmatch(r'&\d', target):
            return f'a redirection into {target or "a file"} (the reviewer writes only through ws task review add)'
    try:
        parts = segments(text)
    except ValueError:
        return 'a command this hook cannot read'
    found = markers(text, cwd)
    for raw in parts:
        words = [w for w in raw if not re.fullmatch(r'\d?>>?|&>|\d?>&\d?|/dev/null|&\d', w)]
        if words and os.path.basename(words[0]) in ('bash', 'sh', 'zsh', 'eval', 'exec', 'source', '.', 'xargs'):
            return f'{os.path.basename(words[0])} can run any command'
        why = None if step(raw, cwd, found) else allowed(words)
        if why:
            return why
        if words and words[0] == 'cd':
            cwd = os.path.normpath(os.path.join(cwd, os.path.expanduser(words[1]) if len(words) > 1 else '~'))
    return None


def main():
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return 0
    if event.get('agent_type') != AGENT:
        return 0
    command = (event.get('tool_input') or {}).get('command') or ''
    why = refusal(command, event.get('cwd') or os.environ.get('CLAUDE_PROJECT_DIR') or os.getcwd())
    if why:
        print(f'ws reviewer: refused ({why}). The reviewer runs builds and tests (amake, autoproj build|test, colcon, '
              'cmake, ctest, make, a compiler, pytest, python -m pytest|unittest, ws ci; in the worktree of ws task '
              'review prepare, the test command it printed, whole or a step at a time, as `cd <cwd> && <step>`), reads (git diff|log|show, '
              'cat, grep, find...) and writes only its report, with ws task review add; it never edits code. Run '
              'each command alone, without redirections.', file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
