#!/usr/bin/env python3
"""Stop hook: a task fork never ends its turn on a question to the user, and a worker stops only once its bounds'
tests pass and its handoff notes are written.

The question: in every task fork (`WS_TASK` set, as `ws claude fork --task` sets it), the lead included, and in a
fork that owns a subtask by assignment (below), a last reply whose last line ends with a question mark blocks the stop
once (`{"decision": "block", "reason": ...}`): the reason says where the question goes instead. The lead asks the user
only through the inbox (`ws task inbox add`); a worker never asks the user: it sends the question to the lead
(SendMessage), who answers it or puts it in the inbox. A question inside a code block, inline code or a quote does not
count. It blocks once in a row only: the stop that follows a question block is not checked for a question again (the
state file records that block; Claude Code's `stop_hook_active` would not do, since it follows the worker's blocks
too). The reply is the event's `last_assistant_message`, else the last assistant message of `transcript_path`
(shared/reply.py, which the waits hook task-wait.py reads it with too).

The rest acts only in a worker of a task: a session whose subtask is `WS_TASK`'s `WS_SUBTASK` (as `ws claude fork
--task --subtask` sets them) and is neither parked nor done, or the `fork` of an active subtask (as `ws task subtask
assign` makes it; the session's name comes from the workspace's .claude/sessions.json). A done subtask is skipped: its
fork can no longer change what its test runs on. The lead and every other session stop freely. A fork that owns
several subtasks is checked on each. It blocks the stop while:

  - the subtask file's "Handoff notes" section is empty (HTML comments do not count);
  - the bounds' tests fail. The command is the subtask's `test` field (`ws task subtask propose|approve --test`), run
    with bash from the workspace root; without one, `ws -C <root> ci <jobs>` with the jobs the workspace's own
    `ci/triggers` names for the subtask's paths; without either there is no test to run, and the notes alone count.
    A run that passed is not repeated while the git state of the bounds' repositories (HEAD, status, diff) is the
    same, so a session that stops twice without a change pays once.

The folder under test: a folder of the bounds that is a git worktree of another repository of the workspace (the
fork's checkout, `scratchpads/<package>/wt-<topic>` of `src/<package>`) is shown at that repository's path while the
tests run (bwrap, the rest of the machine as it is), so both kinds of test, which name `src/<package>`, test the fork's
checkout and not the package's own; its paths count for the triggers as the repository's. Without bwrap the tests run
on the paths as they are.

The end: once the task is `done` (lead) or the worker's subtask is `done`, the hook checks nothing more: the first
stop after it is blocked once, asking for the skill `ws:wrap-up` and a last reply that says the session is finished and
waits for the user to close it; later stops go through. While the task is `merging`, the lead's and an active worker's
stops first run `ws task prs <task>` (at most 60 s, its failures ignored), which marks the task done once no PR holds it
back.

The escape: after WS_TASK_STOP_BLOCKS consecutive blocks (default 3) the next stop goes through, with a message to the
user saying what is still missing; the count starts again at the next stop that passes or is let through. Claude
Code also ends a turn after eight blocks in a row whatever a hook says. WS_TASK_STOP=off turns the hook off,
WS_TASK_TEST_TIMEOUT (seconds, default 600) bounds one test run; a run past it counts as failing. The counts, the
last passing state, whether the last block was a question's and the wrap-ups asked are kept in
$XDG_STATE_HOME/ws/task-stop/<session id>.json, the overlay's mount points next to it.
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

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'shared'))
from reply import ends_on_question, last_reply  # noqa: E402  (shared with task-wait.py)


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


def git_out(folder, *args):
    try:
        done = subprocess.run(['git', '-C', str(folder), *args], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return ''
    return done.stdout.strip() if done.returncode == 0 else ''


def admin_of(worktree):
    """The git folder a worktree's .git file names, None when it is not a worktree."""
    try:
        text = (worktree / '.git').read_text() if (worktree / '.git').is_file() else ''
    except OSError:
        return None
    if not text.startswith('gitdir:'):
        return None
    admin = Path(text[len('gitdir:'):].strip())
    return admin if admin.is_absolute() else (worktree / admin).resolve()


def checkouts(root, paths):
    """{repository: worktree} for each folder of the paths that is a git worktree of another repository in the
    workspace: the fork's checkout, to test in place of the repository's own."""
    found = {}
    top = root.resolve()
    for path in paths:
        base = prefix(path)
        folder = root / base
        if not base or admin_of(folder) is None:
            continue
        common = git_out(folder, 'rev-parse', '--path-format=absolute', '--git-common-dir')
        repo = Path(common).parent if common.endswith('/.git') else None
        if repo and repo.resolve() != folder.resolve() and repo.resolve().is_relative_to(top):
            found[root / repo.resolve().relative_to(top)] = folder
    return found


def as_repositories(root, paths, found):
    """The paths, plus each one inside a worktree of `found` as the same path in its repository."""
    out = list(paths)
    for path in paths:
        for repo, worktree in found.items():
            here, there = worktree.relative_to(root).as_posix(), repo.relative_to(root).as_posix()
            if path == here or path.startswith(here + '/'):
                out.append(there + path[len(here):])
    return out


def overlay(repo, worktree, mount, dotgit, admin_rw=False):
    """bwrap arguments that show `worktree` at `repo`'s path, git working there and at the worktree's own path: the
    repository's git folder mounted at `mount` (read-only with `admin_rw`, but the worktree's own git folder), and both
    .git files replaced by `dotgit`, which names it there."""
    admin = admin_of(worktree)
    moved = f'{mount}/worktrees/{admin.name}'
    dotgit.write_text(f'gitdir: {moved}\n')
    args = ['--ro-bind' if admin_rw else '--bind', str(repo / '.git'), str(mount)]
    if admin_rw:
        args += ['--bind', str(admin), moved]
    return args + ['--bind', str(worktree), str(repo), '--ro-bind', str(dotgit), str(repo / '.git'),
                   '--ro-bind', str(dotgit), str(worktree / '.git')]


def wrapper(found, scratch):
    """The bwrap command line that runs the tests with each worktree of `found` at its repository's path; [] when
    there is none, or no bwrap."""
    bwrap = shutil.which('bwrap')
    if not found or not bwrap:
        return []
    line = [bwrap, '--dev-bind', '/', '/']
    for i, (repo, worktree) in enumerate(sorted(found.items())):
        mount = scratch / f'git-{i}'
        mount.mkdir(parents=True, exist_ok=True)
        line += overlay(repo, worktree, mount, scratch / f'dotgit-{i}')
    return line + ['--die-with-parent', '--']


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


def run_tests(command, root, environ, wrap=()):
    """(passed, the output's last lines)."""
    timeout = int(environ.get('WS_TASK_TEST_TIMEOUT') or 600)
    try:
        done = subprocess.run([*wrap, 'bash', '-c', command], cwd=root, capture_output=True, text=True, timeout=timeout,
                              stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return False, f'(stopped after {timeout} s: WS_TASK_TEST_TIMEOUT)'
    except OSError as error:
        return False, str(error)
    tail = '\n'.join((done.stdout + done.stderr).strip().splitlines()[-25:])
    return done.returncode == 0, tail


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


def read_subtask(path):
    """(front matter, body) of a subtask file, its trailer left out; None when it cannot be read."""
    try:
        text = path.read_text()
    except OSError:
        return None
    trailer = list(re.finditer(r'^<!-- trailer v1\r?$', text, re.M))   # as mdtrailer finds it
    if not re.search(r'\n-->\r?\n?\Z', text):
        trailer = []
    return fields_and_body(text[:trailer[-1].start()] if trailer else text)


def subtask_path(folder, subtask):
    path = folder / f'{subtask}.trailer.md'   # trackable (mdtrack), else plain
    return path if path.is_file() else folder / f'{subtask}.md'


def session_name(root, session_id):
    """The session's name in the workspace's registry, '' when it is not there."""
    try:
        forks = json.loads((root / '.claude' / 'sessions.json').read_text()).get('forks', {})
    except (OSError, ValueError, AttributeError):
        return ''
    name = (forks.get(session_id) or {}).get('name') if isinstance(forks, dict) else ''
    return name if isinstance(name, str) else ''


def assigned(root, name, environ, status='active'):
    """[(task, subtask, path)] of the subtasks in `status` whose `fork` is `name`, in every task of the workspace."""
    home = Path(environ.get('WS_HOME') or Path.home() / 'ws')
    pattern = git_config(root / '.ws' / 'config', 'role.task.path') or git_config(home / '.ws' / 'config',
                                                                                  'role.task.path')
    pattern = (pattern or 'tasks/<package>/<name>/').strip('/')
    shape = re.compile(re.escape(pattern).replace(re.escape('<package>'), '(?P<package>[^/]+)')
                       .replace(re.escape('<name>'), '(?P<name>[^/]+)') + '/subtasks/(?P<sid>[^/]+?)(?:\\.trailer)?\\.md')
    found = []
    for path in sorted(root.glob(pattern.replace('<package>', '*').replace('<name>', '*') + '/subtasks/*.md')):
        match = shape.fullmatch(path.relative_to(root).as_posix())
        read = read_subtask(path) if match else None
        if read and read[0].get('fork') == name and read[0].get('status') == status:
            found.append((f"{match['package']}/{match['name']}", match['sid'], path))
    return found


def owned(root, event, environ):
    """[(task, subtask, path, fields, body)] this session must finish before it stops: WS_TASK's WS_SUBTASK unless
    parked or done, and the active subtasks assigned to it by name."""
    task, subtask = environ.get('WS_TASK') or '', environ.get('WS_SUBTASK') or ''
    mine = []
    if task and subtask:
        mine.append((task, subtask, subtask_path(task_folder(root, task, environ) / 'subtasks', subtask)))
    name = session_name(root, event.get('session_id') or '')
    if name:
        mine += [m for m in assigned(root, name, environ) if m[:2] not in [x[:2] for x in mine]]
    out = []
    for task, subtask, path in mine:
        read = read_subtask(path)
        if read and read[0].get('status') not in ('parked', 'done'):   # done: nothing left it can change
            out.append((task, subtask, path, *read))
    return out


def check(root, task, subtask, path, fields, body, state, scratch, environ):
    """[(short, long)] of what is missing before this subtask lets the session stop, and the notes to show anyway."""
    missing, said = [], []
    if not notes(body):
        missing.append(('the handoff notes', f'Fill in the "Handoff notes" section of {path.relative_to(root)}: what '
                        'is done, what is left, where to look (edit the text below its front matter).'))
    paths = fields.get('paths') if isinstance(fields.get('paths'), list) else []
    found = checkouts(root, paths)
    command = fields.get('test') if isinstance(fields.get('test'), str) else ''
    if not command:
        jobs = trigger_jobs(root, as_repositories(root, paths, found))
        ws = find_ws(environ) if jobs else None
        command = f"'{ws}' -C '{root}' ci {' '.join(jobs)}" if ws else ''
    if not command:
        return missing, said
    wrap = wrapper(found, scratch)
    where = root
    if found and not wrap:
        said.append(f'{subtask} of {task}: no bwrap, so the tests ran on '
                    + ', '.join(str(r.relative_to(root)) for r in sorted(found))
                    + ', not on the fork\'s checkout ' + ', '.join(str(w.relative_to(root)) for _, w in sorted(found.items())))
    elif found:
        where = ', '.join(f'{w.relative_to(root)} at {r.relative_to(root)}' for r, w in sorted(found.items()))
    passed_states = state.setdefault('passed', {})
    if not isinstance(passed_states, dict):
        passed_states = state['passed'] = {}
    key = state_key(root, paths, command + ' ' + ' '.join(wrap))
    if key and passed_states.get(f'{task} {subtask}') == key:
        return missing, []
    passed, tail = run_tests(command, root, environ, wrap)
    if passed:   # the state after the run: what the tests themselves leave (caches) is part of it
        passed_states[f'{task} {subtask}'] = state_key(root, paths, command + ' ' + ' '.join(wrap))
    else:
        missing.append((f'passing tests ({command})', f'The tests of your bounds fail ({subtask} of {task}). The command, run from {root}'
                        + (f' with {where}' if where != root else '') + f':\n  {command}\nIts last lines:\n{tail}'
                        + ''.join(f'\n({s})' for s in said)))
    return missing, said


def task_status(root, task, environ):
    """The task's `status` field, '' when its file cannot be read."""
    folder = task_folder(root, task, environ)
    for name in ('task.trailer.md', 'task.md'):
        try:
            text = (folder / name).read_text()
        except OSError:
            continue
        trailer = list(re.finditer(r'^<!-- trailer v1\r?$', text, re.M))
        status = fields_and_body(text[:trailer[-1].start()] if trailer else text)[0].get('status')
        return status if isinstance(status, str) else ''
    return ''


def check_prs(root, task, environ):
    """`ws task prs <task>`: reads the PRs of a `merging` task again, and marks it done once none holds it back."""
    ws = find_ws(environ)
    if not ws:
        return
    try:
        subprocess.run([ws, '-C', str(root), 'task', 'prs', task], cwd=root, capture_output=True, timeout=60,
                       stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        pass


def wrap_up(state, state_file, ended):
    """The one block that asks a finished session for its wrap-up: `ended` is [(task, subtask)], subtask '' for the
    lead's task; None once each was asked."""
    asked = state.get('wrapped') if isinstance(state.get('wrapped'), list) else []
    new = [(t, s) for t, s in ended if f'{t} {s}'.strip() not in asked]
    if not new:
        return None
    state['wrapped'] = asked + [f'{t} {s}'.strip() for t, s in new]
    save(state_file, state)
    if new[0][1]:
        what = ' and '.join(f'{s} of the task {t}' for t, s in new) + (' are done' if len(new) > 1 else ' is done')
    else:
        what = f'The task {new[0][0]} is done: no PR of its subtasks is open'
    return {'decision': 'block',
            'reason': f'{what}, so there is nothing left to check or to build. Run the skill `ws:wrap-up` now, then end '
                      'the turn on a last reply that says you are finished and are waiting for the user to close this '
                      'session. Do not end the session yourself and do not start other work.'}


def finished(root, state, state_file, environ, ended):
    """The wrap-up block of a session with nothing left to check: the lead (WS_TASK, no WS_SUBTASK) once its task is
    done; a worker once its subtasks are, WS_SUBTASK's and those assigned to it by name (`ended`); None otherwise."""
    task, subtask = environ.get('WS_TASK') or '', environ.get('WS_SUBTASK') or ''
    if task and not subtask:
        return wrap_up(state, state_file, [(task, '')]) if task_status(root, task, environ) == 'done' else None
    if task:
        read = read_subtask(subtask_path(task_folder(root, task, environ) / 'subtasks', subtask))
        if read and read[0].get('status') == 'done' and (task, subtask) not in ended:
            ended = [(task, subtask)] + ended
    return wrap_up(state, state_file, ended)


def decide(event, environ):
    """(what to print, or None to stop quietly)."""
    root = Path(environ.get('CLAUDE_PROJECT_DIR') or event.get('cwd') or '.')
    if environ.get('WS_TASK_STOP') == 'off' or not (root / '.ws' / 'config').is_file():
        return None
    task, subtask = environ.get('WS_TASK') or '', environ.get('WS_SUBTASK') or ''
    mine = owned(root, event, environ)
    ended = []   # the done subtasks assigned to it by name, for its wrap-up; never the lead's
    if not mine and not (task and not subtask):
        name = session_name(root, event.get('session_id') or '')
        ended = [m[:2] for m in assigned(root, name, environ, 'done')] if name else []
    if not task and not mine and not ended:
        return None
    if not task:   # a fork assigned its subtask: the question goes where that subtask's worker sends it
        task, subtask = (mine or ended)[0][:2]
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
    lead = bool(environ.get('WS_TASK')) and not environ.get('WS_SUBTASK')
    if (mine or lead) and task_status(root, task, environ) == 'merging':
        check_prs(root, task, environ)   # the lead's or an active worker's: may mark the task done
    if not mine:   # nothing left to check: a finished session is asked once for its wrap-up
        return finished(root, state, state_file, environ, ended)

    missing, said = [], []
    for task, subtask, path, fields, body in mine:
        more, told = check(root, task, subtask, path, fields, body, state, state_file.with_suffix('.mnt'), environ)
        missing += more
        said += told
    which = ' and '.join(f'{s} of the task {t}' for t, s, *_ in mine)

    limit = int(environ.get('WS_TASK_STOP_BLOCKS') or 3)
    if not missing:
        state['blocks'] = 0
        save(state_file, state)
        return {'systemMessage': 'ws task: ' + '; '.join(said)} if said else None
    if state.get('blocks', 0) >= limit:
        state['blocks'] = 0
        save(state_file, state)
        return {'systemMessage': f'ws task: {which} stopped after {limit} blocks in a row, with this still '
                                 'missing: ' + ', '.join(short for short, _ in missing)}
    state['blocks'] = state.get('blocks', 0) + 1
    save(state_file, state)
    return {'decision': 'block',
            'reason': f'You work on {which}; before you stop:\n- '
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
