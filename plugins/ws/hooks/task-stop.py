#!/usr/bin/env python3
"""Stop hook: a task fork never ends its turn on a question to the user, and a worker stops only once its bounds'
tests pass and its handoff notes are written.

The question: in every task fork (`WS_TASK` set, as `ws claude fork --task` sets it), the lead included, a last reply
whose last line ends with a question mark blocks the stop once (`{"decision": "block", "reason": ...}`): the reason
says where the question goes instead. The lead asks the user only through the inbox (`ws task inbox add`); a worker
never asks the user: it sends the question to the lead (SendMessage), who answers it or puts it in the inbox. A
question inside a code block, inline code or a quote does not count. It blocks once in a row only: the stop that
follows a question block is not checked for a question again (the state file records that block; Claude Code's
`stop_hook_active` would not do, since it follows the worker's blocks too). The reply is the event's
`last_assistant_message`, else the last assistant message of `transcript_path`.

The rest acts only in a worker of a task (`WS_SUBTASK` not empty too, as `ws claude fork --task --subtask` sets it)
whose subtask is not parked; the lead and every other session stop freely. It blocks the stop while:

  - the subtask file's "Handoff notes" section is empty (HTML comments do not count);
  - the bounds' tests fail. The command is the subtask's `test` field (`ws task subtask propose|approve --test`), run
    with bash from the workspace root; without one, `ws -C <root> ci <jobs>` with the jobs the workspace's own
    `ci/triggers` names for the subtask's paths; without either there is no test to run, and the notes alone count.
    A run that passed is not repeated while the git state of the bounds' repositories (HEAD, status, diff) is the
    same, so a session that stops twice without a change pays once.

The escape: after WS_TASK_STOP_BLOCKS consecutive blocks (default 3) the next stop goes through, with a message to the
user saying what is still missing; the count starts again at the next stop that passes or is let through. Claude
Code also ends a turn after eight blocks in a row whatever a hook says. WS_TASK_STOP=off turns the hook off,
WS_TASK_TEST_TIMEOUT (seconds, default 600) bounds one test run; a run past it counts as failing. The counts and the
last passing state, and whether the last block was a question's, are kept in
$XDG_STATE_HOME/ws/task-stop/<session id>.json.
"""
import fnmatch
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path


def git_config(path, key):
    try:
        done = subprocess.run(['git', 'config', '-f', str(path), key], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return ''
    return done.stdout.strip() if done.returncode == 0 else ''


def task_folder(root, task, environ):
    package, _, name = task.rpartition('/')
    home = Path(environ.get('WS_HOME') or Path.home() / 'ws')
    pattern = git_config(root / '.ws' / 'config', 'role.task.path') or git_config(home / '.ws' / 'config',
                                                                                  'role.task.path')
    pattern = (pattern or 'tasks/<package>/<name>/').strip('/')
    return root / pattern.replace('<package>', package).replace('<name>', name)


def fields_and_body(text):
    """(front matter as {key: raw value}, body): enough for the fields this hook reads."""
    match = re.match(r'---\n(.*?\n)?---\n?(.*)', text, re.S)
    if not match:
        return {}, text
    fields = {}
    for line in (match.group(1) or '').splitlines():
        key, colon, value = line.partition(':')
        if colon and not line.startswith((' ', '\t')):
            value = value.strip()
            if value[:1] in '"[{':
                try:
                    value = json.loads(value)
                except ValueError:
                    pass
            fields[key.strip()] = None if value in ('', 'null', '~') else value
    return fields, match.group(2)


def notes(body):
    """The text of the "Handoff notes" section, without its HTML comments."""
    match = re.search(r'^## Handoff notes[ \t]*\n(.*?)(?=^## |\Z)', body, re.S | re.M)
    return re.sub(r'<!--.*?-->', '', match.group(1), flags=re.S).strip() if match else ''


def prefix(glob):
    parts = []
    for part in glob.strip('/').split('/'):
        if any(c in part for c in '*?['):
            break
        parts.append(part)
    return '/'.join(parts)


def trigger_jobs(root, paths):
    """The jobs the workspace's own ci/triggers names for the subtask's paths (each path's fixed prefix)."""
    triggers = root / 'ci' / 'triggers'
    try:
        lines = triggers.read_text().splitlines()
    except OSError:
        return []
    jobs = []
    for line in lines:
        words = line.split('#', 1)[0].split()
        if len(words) < 2 or words[0].startswith('~ws/'):
            continue
        for path in paths:
            base = prefix(path)
            if base and (fnmatch.fnmatchcase(base + '/x', words[0]) or fnmatch.fnmatchcase(base, words[0])):
                jobs += [j for j in words[1:] if j not in jobs]
    return jobs


def find_ws(environ):
    for folder in environ.get('PATH', '').split(os.pathsep) + [environ.get('XDG_BIN_HOME') or '',
                                                              str(Path.home() / '.local' / 'bin')]:
        if folder and os.access(os.path.join(folder, 'ws'), os.X_OK):
            return os.path.join(folder, 'ws')
    return shutil.which('ws')


def state_key(root, paths, command):
    """What a passing run is good for: the command and the git state of every repository the paths lie in."""
    digest = hashlib.sha256(command.encode())
    repos = set()
    for path in paths:
        folder = root / prefix(path)
        while folder != root and not folder.is_dir():
            folder = folder.parent
        try:
            top = subprocess.run(['git', '-C', str(folder), 'rev-parse', '--show-toplevel'], capture_output=True,
                                 text=True, timeout=10).stdout.strip()
        except (OSError, subprocess.TimeoutExpired):
            return None
        if not top:
            return None
        repos.add(top)
    for repo in sorted(repos):
        for args in (['rev-parse', 'HEAD'], ['status', '--porcelain'], ['diff', 'HEAD']):
            try:
                out = subprocess.run(['git', '-C', repo, *args], capture_output=True, timeout=30).stdout
            except (OSError, subprocess.TimeoutExpired):
                return None
            digest.update(out)
    return digest.hexdigest() if repos else None


def run_tests(command, root, environ):
    """(passed, the output's last lines)."""
    timeout = int(environ.get('WS_TASK_TEST_TIMEOUT') or 600)
    try:
        done = subprocess.run(['bash', '-c', command], cwd=root, capture_output=True, text=True, timeout=timeout,
                              stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return False, f'(stopped after {timeout} s: WS_TASK_TEST_TIMEOUT)'
    except OSError as error:
        return False, str(error)
    tail = '\n'.join((done.stdout + done.stderr).strip().splitlines()[-25:])
    return done.returncode == 0, tail


def last_reply(event):
    """The text of the turn's last reply: the event's own copy, else the transcript's last assistant message."""
    if isinstance(event.get('last_assistant_message'), str):
        return event['last_assistant_message']
    text = ''
    try:
        with open(event.get('transcript_path') or '', errors='ignore') as transcript:
            for line in transcript:
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                message = entry.get('message') if isinstance(entry, dict) else None
                if entry.get('type') != 'assistant' or not isinstance(message, dict):
                    continue
                content = message.get('content')
                parts = [content] if isinstance(content, str) else [
                    c.get('text', '') for c in content or [] if isinstance(c, dict) and c.get('type') == 'text']
                if any(p.strip() for p in parts):
                    text = '\n'.join(parts)
    except OSError:
        return ''
    return text


def ends_on_question(text):
    """Whether the reply's last line of prose ends with a question mark: code blocks, inline code and quotes left
    out."""
    lines, fence = [], None
    for line in text.splitlines():
        mark = re.match(r'\s*(`{3,}|~{3,})', line)
        if fence:
            if mark and mark.group(1)[0] == fence[0] and len(mark.group(1)) >= len(fence):
                fence = None
            continue
        if mark:
            fence = mark.group(1)
            continue
        if re.match(r'\s*>', line):
            continue
        lines.append(re.sub(r'(`+).*?\1', '', line))
    prose = [line.strip() for line in lines if line.strip()]
    return bool(prose) and prose[-1].rstrip('*_)"\'\u201d ').endswith(('?', '\uff1f'))


def question_reason(task, subtask, root, environ):
    """Where the question goes instead: the inbox for the lead, the lead for a worker."""
    if not subtask:
        return (f'Your reply ends on a question to the user. You lead the task {task}: the lead asks the user only '
                f'through the inbox: `ws task inbox add {task} '
                '--type <gate|contract|decision-batch|criterion|approval> ...`. '
                'A question outside a gate becomes a decision (`ws task decision add`) that goes in one '
                'decision-batch. Move the question there, then end the turn on a reply that asks nothing.')
    lead = ''
    try:
        folder = task_folder(root, task, environ)
        for name in ('task.trailer.md', 'task.md'):
            if (folder / name).is_file():
                lead = fields_and_body((folder / name).read_text())[0].get('lead') or ''
                break
    except OSError:
        pass
    to = f'the lead, {lead},' if isinstance(lead, str) and lead else 'the lead (its name: `ws task show ' + task + '`)'
    return (f'Your reply ends on a question to the user. You work on {subtask} of the task {task}: a worker never asks '
            f'the user: send the question to {to} by SendMessage; the lead answers it or puts it in the inbox. Then '
            'end the turn on a reply that asks nothing.')


def load(path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


def save(path, state):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(state))
    os.replace(temporary, path)


def decide(event, environ):
    """(what to print, or None to stop quietly)."""
    task, subtask = environ.get('WS_TASK') or '', environ.get('WS_SUBTASK') or ''
    root = Path(environ.get('CLAUDE_PROJECT_DIR') or event.get('cwd') or '.')
    if not task or environ.get('WS_TASK_STOP') == 'off' or not (root / '.ws' / 'config').is_file():
        return None
    session = re.sub(r'[^A-Za-z0-9._-]', '_', event.get('session_id') or 'unknown')
    state_home = Path(environ.get('XDG_STATE_HOME') or Path.home() / '.local' / 'state')
    state_file = state_home / 'ws' / 'task-stop' / f'{session}.json'
    state = load(state_file)
    if state.pop('asked', False):   # the last stop was a question block: this one goes on to the other checks
        save(state_file, state)
    elif ends_on_question(last_reply(event)):
        state['asked'] = True
        save(state_file, state)
        return {'decision': 'block', 'reason': question_reason(task, subtask, root, environ)}
    if not subtask:
        return None
    folder = task_folder(root, task, environ) / 'subtasks'
    path = folder / f'{subtask}.trailer.md'   # trackable (mdtrack), else plain
    if not path.is_file():
        path = folder / f'{subtask}.md'
    try:
        text = path.read_text()
        trailer = list(re.finditer(r'^<!-- trailer v1\r?$', text, re.M))   # as mdtrailer finds it
        if not re.search(r'\n-->\r?\n?\Z', text):
            trailer = []
        fields, body = fields_and_body(text[:trailer[-1].start()] if trailer else text)
    except OSError:
        return None
    if fields.get('status') == 'parked':
        return None

    missing = []
    if not notes(body):
        missing.append(('the handoff notes', f'Fill in the "Handoff notes" section of {path.relative_to(root)}: what '
                        'is done, what is left, where to look (edit the text below its front matter).'))
    paths = fields.get('paths') if isinstance(fields.get('paths'), list) else []
    command = fields.get('test') if isinstance(fields.get('test'), str) else ''
    if not command:
        jobs = trigger_jobs(root, paths)
        ws = find_ws(environ) if jobs else None
        command = f"'{ws}' -C '{root}' ci {' '.join(jobs)}" if ws else ''
    if command:
        key = state_key(root, paths, command)
        if not (key and state.get('passed') == key):
            passed, tail = run_tests(command, root, environ)
            if passed:   # the state after the run: what the tests themselves leave (caches) is part of it
                state['passed'] = state_key(root, paths, command)
            else:
                missing.append((f'passing tests ({command})', f'The tests of your bounds fail. The command, run '
                                f'from {root}:\n  {command}\nIts last lines:\n{tail}'))

    limit = int(environ.get('WS_TASK_STOP_BLOCKS') or 3)
    if not missing:
        state['blocks'] = 0
        save(state_file, state)
        return None
    if state.get('blocks', 0) >= limit:
        state['blocks'] = 0
        save(state_file, state)
        return {'systemMessage': f'ws task: {subtask} of {task} stopped after {limit} blocks in a row, with this still '
                                 'missing: ' + ', '.join(short for short, _ in missing)}
    state['blocks'] = state.get('blocks', 0) + 1
    save(state_file, state)
    return {'decision': 'block',
            'reason': f'You work on {subtask} of the task {task}; before you stop:\n- '
                      + '\n- '.join(long for _, long in missing)
                      + f'\n(Block {state["blocks"]} of {limit}: then the stop goes through and the user is told '
                        'what is missing.)'}


def main():
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return 0
    try:
        out = decide(event, os.environ)
    except Exception:   # a hook that fails never keeps a session from stopping
        return 0
    if out:
        print(json.dumps(out))
    return 0


if __name__ == '__main__':
    sys.exit(main())
