#!/usr/bin/env python3
"""PreToolUse hook on Write, Edit, MultiEdit, NotebookEdit, Bash, Read, Grep, Glob and AskUserQuestion: who may write
which file of a task (ADR 0003, D2), the asks no fork reads (D10), and where a fork's questions go.

Acts only in a session on a task (`WS_TASK` set, as `ws claude fork --task` sets it); every other session passes. The
role comes from `WS_SUBTASK`: a worker on that subtask, or the lead when it is empty. Refused, with what to run
instead (exit 2, the reason on stderr):

  - in the task folder, a worker writes only its own subtask file, the lead only plan.md, decisions/ and inbox/;
    either also a subtask file whose `fork` names the session (`ws task subtask assign`); contracts/ only a worker
    whose bounds name them, until G2 is approved; nobody task.md or reviews/;
  - nobody changes the front matter `ws task` writes (task.md, subtasks/, decisions/, inbox/, reviews/): the edit
    is applied to the file as it is, and its front matter compared;
  - task.md, a subtask and an inbox item are named `<name>.md` or, trackable, `<name>.trailer.md`: both are the same
    file to these rules;
  - outside the task folder, through Write, Edit and NotebookEdit, a file of the workspace outside the session's
    bounds (its `paths` in .claude/sessions.json); files outside the workspace are not the guard's.

The asks of the review page (`inbox/<item>/asks/`) are the user's: no fork on the task reads or writes them. Read,
Grep and Glob are refused a path in such a folder (or an item's folder, or a pattern naming `asks/`), and Bash a
command naming `/asks/` or running `ws task ask|asks`; a Grep or Glob of a wider folder still finds them, which this
guard cannot tell apart from honest work (best effort).

Bash is checked for writes into the task folder only (redirections, tee, sed -i, cp, mv, rm, touch, truncate):
outside it a command writes build trees, caches and logs the bounds do not name, and catching those by parsing the
shell would refuse honest work while missing the rest. `ws task` itself is the writer of the front matter, so it
passes.

The user is asked only through the task's inbox, so AskUserQuestion is refused in every fork on the task: the lead
asks through the inbox (`ws task inbox add`), a worker asks the lead (SendMessage), who answers it or puts it in the
inbox. The refusal names the command for the fork's role.
"""
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

TASK_FILES = ('task.md', 'task.trailer.md')
OWNED = TASK_FILES + ('subtasks/', 'decisions/', 'inbox/', 'reviews/')   # front matter written by ws task only
SEPARATORS = {';', '&&', '||', '|', '&', '|&', '(', ')', ';;'}
HEREDOC = re.compile(r"<<(-?)\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\2")
WRITERS = {'tee', 'sed', 'perl', 'cp', 'mv', 'rm', 'touch', 'truncate', 'install', 'ln', 'dd'}
ASKS = re.compile(r'(?:^|/)inbox/[^/]+/asks(?:/|\Z)')
ASKS_GLOB = re.compile(r'(?:^|/)asks(?:/|\Z)')
ASKS_COMMAND = re.compile(r'/asks(?:/|[\s\'"]|\Z)|\bws(?:\s+-C\s+\S+)?\s+task\s+asks?\b')


class Refused(Exception):
    pass


# ----- the session and its task ---------------------------------------------------------------------------------------

def git_config(path, key):
    try:
        done = subprocess.run(['git', 'config', '-f', str(path), key], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return ''
    return done.stdout.strip() if done.returncode == 0 else ''


def task_folder(root, task):
    """The task's folder: the role `task` of the workspace's or the instance's .ws/config, else tasks/<p>/<n>/."""
    package, _, name = task.rpartition('/')
    home = Path(os.environ.get('WS_HOME') or Path.home() / 'ws')
    pattern = git_config(root / '.ws' / 'config', 'role.task.path') or git_config(home / '.ws' / 'config',
                                                                                  'role.task.path')
    pattern = (pattern or 'tasks/<package>/<name>/').strip('/')
    return root / pattern.replace('<package>', package).replace('<name>', name)


def registered(root, session_id):
    """The session's entry in the workspace's registry, {} when it is not there."""
    try:
        forks = json.loads((root / '.claude' / 'sessions.json').read_text()).get('forks', {})
    except (OSError, ValueError):
        return {}
    return forks.get(session_id) or {}


def bounds(root, session_id):
    """The session's paths from the workspace's registry, or None when it is not there (no bounds to check)."""
    paths = registered(root, session_id).get('paths')
    return [str(p) for p in paths] if paths else None


def fork_of(path):
    """The `fork` field of a subtask file's front matter, '' without one."""
    match = re.search(r'^fork:[ \t]*(.*?)[ \t]*$', front_matter(read(path)), re.M)
    value = match.group(1) if match else ''
    if value and value[0] in '"\'':
        try:
            value = json.loads(value) if value[0] == '"' else value.strip("'")
        except ValueError:
            return ''
    return '' if value in ('null', '~') else value


def glob_regex(pattern):
    """A bound as a regex: `**` any path, `*` and `?` within one part."""
    out, i = '', 0
    while i < len(pattern):
        if pattern.startswith('**/', i):
            out, i = out + '(?:.*/)?', i + 3
        elif pattern.startswith('**', i):
            out, i = out + '.*', i + 2
        elif pattern[i] == '*':
            out, i = out + '[^/]*', i + 1
        elif pattern[i] == '?':
            out, i = out + '[^/]', i + 1
        else:
            out, i = out + re.escape(pattern[i]), i + 1
    return re.compile(out + r'\Z')


def in_bounds(rel, absolute, paths):
    for bound in paths:
        target = absolute if bound.startswith('/') else rel
        if glob_regex(bound.rstrip('/')).match(target) or glob_regex(bound.rstrip('/') + '/**').match(target):
            return True
    return False


def front_matter(text):
    """The front matter block of a file's text, '' without one."""
    match = re.match(r'---\n(.*?\n)?---(\n|\Z)', text or '', re.S)
    return match.group(0) if match else ''


def task_front_matter(folder):
    return front_matter(read(folder / 'task.trailer.md') or read(folder / 'task.md'))


def lead_of(folder):
    """The `lead` field of task.md's front matter, '' without one."""
    match = re.search(r'^lead:[ \t]*["\']?(.*?)["\']?[ \t]*$', task_front_matter(folder), re.M)
    return '' if not match or match.group(1) in ('null', '~') else match.group(1)


def g2_approved(folder):
    text = task_front_matter(folder)
    match = re.search(r'^gates:\s*(\{.*\})\s*$', text, re.M)
    try:
        return json.loads(match.group(1))['G2']['status'] == 'approved' if match else False
    except (ValueError, KeyError, TypeError):
        return False


def read(path):
    try:
        return Path(path).read_text()
    except (OSError, UnicodeDecodeError):
        return ''


# ----- the rules ------------------------------------------------------------------------------------------------------

class Guard:
    def __init__(self, root, task, subtask, session_id):
        self.root = Path(root)
        self.task, self.subtask = task, subtask
        self.folder = task_folder(self.root, task)
        self.paths = bounds(self.root, session_id)
        self.name = registered(self.root, session_id).get('name') or ''
        self.role = f'the worker of {subtask}' if subtask else 'the lead'

    def place(self, path):
        """(path relative to the workspace or None when outside it, path relative to the task folder or None)."""
        path = Path(os.path.abspath(path))
        for root, folder in ((self.root, self.folder), (self.root.resolve(), self.folder.resolve())):
            for candidate in (path, path.resolve()):
                try:
                    rel = candidate.relative_to(root).as_posix()
                except ValueError:
                    continue
                try:
                    return rel, candidate.relative_to(folder).as_posix()
                except ValueError:
                    return rel, None
        return None, None

    def check(self, path, new_text=None, tool='Write'):
        """Refuses (Refused) a write of `path`; `new_text` is the file's content after it, when known."""
        rel, in_task = self.place(path)
        if rel is None:
            return
        if in_task is None:
            if self.paths is not None and tool != 'Bash' and not in_bounds(rel, os.path.abspath(path), self.paths):
                raise Refused(f'{rel} is outside your bounds ({", ".join(self.paths)}). Widen them first if the task '
                              'needs it (ws claude scope --paths <glob>), or, as a worker, propose a subtask for it: '
                              f'ws task subtask propose {self.task} --title "<t>" --why "<w>" --paths <glob>')
            return
        self.check_task_file(in_task, rel)
        if in_task.startswith(OWNED) and new_text is not None:
            old = front_matter(read(path))
            if front_matter(new_text) != old:
                raise Refused(f"the front matter of {rel} is ws task's: change it with ws task ({self.how(in_task)}), "
                              'and edit only the text below it')

    def asks_refusal(self, rel):
        return Refused(f"{rel} is the user's asks of the review page, kept apart from the review: no fork on the task "
                       'reads or writes them. What the user wants changed reaches the lead as review comments.')

    def check_read(self, path, pattern=''):
        """Refuses a Read, Grep or Glob of the task's asks: a path in an asks folder or an item's folder, or a
        pattern naming asks/."""
        if pattern and ASKS_GLOB.search(pattern.replace(os.sep, '/')):
            raise self.asks_refusal(pattern)
        if not path:
            return
        rel, in_task = self.place(path)
        if in_task is None:
            return
        if ASKS.search(in_task) or re.fullmatch(r'inbox/i\d+/?', in_task):
            raise self.asks_refusal(rel)
        if pattern and ASKS.search(f'{in_task}/{pattern}'.replace(os.sep, '/')):
            raise self.asks_refusal(rel)

    def check_task_file(self, in_task, rel):
        own = f'subtasks/{self.subtask}.md'
        if ASKS.search(in_task) or re.fullmatch(r'inbox/i\d+', in_task):
            raise self.asks_refusal(rel)
        if in_task in TASK_FILES:
            raise Refused(f"task.md is the user's: ws task new, ws task close and the answers to gate items write it "
                          f'(ws task inbox approve {self.task} i<N>)')
        if in_task.startswith('reviews/'):
            raise Refused(f"{rel} is the reviewer's report: it is written by ws task review add {self.task} ...")
        if in_task.startswith('contracts/'):
            if self.subtask and self.paths is not None and in_bounds(rel, '', self.paths) \
                    and not g2_approved(self.folder):
                return
            raise Refused(f'{rel} is a contract: only the subtask drafting it writes it, until G2 is approved; then '
                          f'only the user. Ask for a change with: ws task inbox add {self.task} --type contract '
                          '--title "<what changes>" --refs <contract>')
        if self.assigned(in_task):
            return
        if self.subtask:
            if in_task in (own, f'subtasks/{self.subtask}.trailer.md'):
                return
            raise Refused(f'{self.role} writes only its own subtask file ({own}) in the task folder; '
                          f'{rel} is not yours. Tell the lead (ws claude request <lead> "<what>") or propose a subtask '
                          f'(ws task subtask propose {self.task} ...)')
        if in_task == 'plan.md' or in_task.startswith(('decisions/', 'inbox/')):
            return
        raise Refused(f"the lead writes plan.md, decisions/ and inbox/ of the task folder; {rel} is not the lead's "
                      f'({self.how(in_task)})')

    def assigned(self, in_task):
        """A subtask file whose `fork` names this session: given to it by `ws task subtask assign`."""
        return bool(self.name and re.fullmatch(r'subtasks/s\d+(?:\.trailer)?\.md', in_task)
                    and fork_of(self.folder / in_task) == self.name)

    def ask_refusal(self):
        """Where a question to the user goes instead, for this fork's role."""
        if self.subtask:
            lead = lead_of(self.folder)
            to = f'SendMessage to {lead}' if lead else f"SendMessage to the lead's name, from ws task show {self.task}"
            return Refused(f"the user is asked only through the task's inbox, and a worker never asks the user: send "
                           f'the question to the lead ({to}), who answers it or puts it in the inbox')
        return Refused("the user is asked only through the task's inbox: ws task inbox add "
                       f'{self.task} --type <gate|contract|decision-batch|criterion|approval> --title "<the question>" '
                       '--text '
                       f'"<what it asks>". A question outside a gate becomes a decision (ws task decision add {self.task} '
                       '...) that goes in one decision-batch')

    def how(self, in_task):
        if in_task.startswith('subtasks/'):
            return f'ws task subtask propose|approve|park|done {self.task} ...'
        if in_task.startswith('decisions/'):
            return f'ws task decision add {self.task} ...'
        if in_task.startswith('inbox/'):
            return f'ws task inbox add|approve|changes|park {self.task} ...'
        if in_task.startswith('reviews/'):
            return f'ws task review add {self.task} ...'
        return f'ws task ... {self.task}'


# ----- the tools ------------------------------------------------------------------------------------------------------

def edited(path, tool_input, multi=False):
    """The file's text after an Edit or MultiEdit, None when the edit would not apply (Claude Code refuses it)."""
    text = read(path)
    edits = tool_input.get('edits') if multi else [tool_input]
    for edit in edits or []:
        old, new = edit.get('old_string') or '', edit.get('new_string') or ''
        if not old:
            text = new + text if not text else text
            continue
        if old not in text:
            return None
        text = text.replace(old, new) if edit.get('replace_all') else text.replace(old, new, 1)
    return text


def without_heredocs(command):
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


def bash_targets(command, cwd):
    """The files a command line writes through redirections, tee, sed -i, perl -i, cp, mv, rm, touch, truncate,
    install, ln and dd; a command it cannot read gives none."""
    try:
        lexer = shlex.shlex(without_heredocs(command).replace('\n', ' ; '), posix=True,
                            punctuation_chars=';&|()<>')
        lexer.whitespace_split = True
        tokens = list(lexer)
    except ValueError:
        return []
    targets, words, segments = [], [], []
    for n, token in enumerate(tokens):
        if token in SEPARATORS:
            segments.append(words)
            words = []
        elif token in ('>', '>>', '&>', '>|', '&>>') and n + 1 < len(tokens):
            targets.append(tokens[n + 1])
        elif n and tokens[n - 1] in ('>', '>>', '&>', '>|', '&>>'):
            continue
        else:
            words.append(token)
    segments.append(words)
    for words in segments:
        while words and '=' in words[0] and words[0].split('=', 1)[0].isidentifier():
            words = words[1:]
        if not words:
            continue
        name, rest = os.path.basename(words[0]), [w for w in words[1:] if w not in ('<', '<<')]
        if name == 'ws' and 'task' in rest[:3]:
            continue
        args = [w for w in rest if not w.startswith('-')]
        if name == 'tee' or name in ('rm', 'touch', 'truncate'):
            targets += args
        elif name in ('sed', 'perl') and any(w.startswith(('-i', '--in-place')) or w == '-pi' for w in rest):
            targets += args[1:] if name == 'sed' else args
        elif name in ('cp', 'mv', 'install', 'ln') and args:
            targets.append(args[-1])
        elif name == 'dd':
            targets += [w[3:] for w in rest if w.startswith('of=')]
    out = []
    for target in targets:
        if not target or target.startswith('&') or target == '/dev/null' or '$' in target:
            continue
        out.append(os.path.join(cwd, os.path.expanduser(target)))
    return out


def decide(event, environ):
    """None when the call may go on, else the reason it is refused."""
    task = environ.get('WS_TASK') or ''
    root = environ.get('CLAUDE_PROJECT_DIR') or event.get('cwd') or ''
    if not task or '/' not in task or not root or not (Path(root) / '.ws' / 'config').is_file():
        return None
    guard = Guard(root, task, environ.get('WS_SUBTASK') or '', event.get('session_id') or '')
    tool, given = event.get('tool_name') or '', event.get('tool_input') or {}
    try:
        if tool == 'AskUserQuestion':
            raise guard.ask_refusal()
        if tool == 'Write':
            guard.check(given.get('file_path') or '', given.get('content') or '', 'Write')
        elif tool in ('Edit', 'MultiEdit'):
            path = given.get('file_path') or ''
            guard.check(path, edited(path, given, tool == 'MultiEdit'), tool)
        elif tool == 'NotebookEdit':
            guard.check(given.get('notebook_path') or '', None, tool)
        elif tool == 'Read':
            guard.check_read(given.get('file_path') or '')
        elif tool in ('Grep', 'Glob'):
            cwd = event.get('cwd') or root
            path = os.path.join(cwd, os.path.expanduser(given.get('path') or '.'))
            guard.check_read(path, (given.get('glob') or '') if tool == 'Grep' else (given.get('pattern') or ''))
        elif tool == 'Bash':
            cwd = event.get('cwd') or root
            command = given.get('command') or ''
            if ASKS_COMMAND.search(command):
                raise Refused("the command reaches the user's asks of the review page (an asks/ folder, or ws task "
                              'ask|asks), kept apart from the review: no fork on the task reads or writes them. What '
                              'the user wants changed reaches the lead as review comments.')
            for target in bash_targets(given.get('command') or '', cwd):
                rel, in_task = guard.place(target)
                if in_task is not None:
                    guard.check(target, None, 'Bash')
                    if in_task.startswith(OWNED):
                        raise Refused(f"{rel} holds front matter ws task writes: edit its text with Edit, not the "
                                      f'shell, and its front matter with ws task ({guard.how(in_task)})')
    except Refused as refused:
        return f'{refused} [task {task}, you are {guard.role}]'
    return None


def main():
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return 0
    try:
        why = decide(event, os.environ)
    except Exception:   # the guard never breaks a session over a case it did not foresee
        return 0
    if why:
        print(f'ws task guard: {why}', file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
