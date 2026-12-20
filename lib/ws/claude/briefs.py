"""Briefs: where a session's goal stands and the questions it waits on, read by the VS Code window. One file per
session, <workspace>/.ws/agents/briefs/<stem>.json, written only through `ws claude brief`, which keeps the open
questions from one call to the next and checks the format on every write.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
from pathlib import Path

from . import bounds, sessions
from ..lib.files import FileLock, lock_path
from .place import ClaudeError, Place, stem
from .text import bold, dim, now_iso, style

VERSION = 2

_INTRO = ('Your brief: the VS Code window shows, under your terminal, where your goal stands and a form with the '
          'questions still open on it. Keep it with `ws claude brief` (never edit its file); the goal is your '
          '`ws claude scope --goal`.')
_SET = ('- At the end of a turn that moved your goal (a step done, a decision taken, a point opened or closed): '
        '`ws claude brief set --done "<one to three lines>" --next "<one line: what comes next, what waits for the '
        'user>"`. A turn that changes nothing runs nothing.')
_SIDE = '- A turn on a side question leaves done and next as they are: a side answer is never written into done.'

NOTICE = '\n'.join([
    _INTRO,
    _SET,
    _SIDE,
    '- Every question your reply asks the user goes in the brief, after your reply\'s last question: '
    '`ws claude brief ask "<text>" [--option "<label>[=<detail>]"]... [--recommend <label>] [--link <path>[:<line>]]`, '
    '`--side` for one off the goal; it prints its id. Ask there and end your turn; do not use Claude Code\'s own '
    'question tool (AskUserQuestion), whose answer must be typed in the terminal.',
    '- The brief keeps its questions from one call to the next: `ws claude brief show` lists them; '
    '`ws claude brief drop <id>...` removes those answered in chat or no longer applying.',
    '- The answers come as one prompt, `Answers to your brief of <time>:` then `<id>: <answer>` per line; your next '
    '`set` clears the questions answered.',
])

# A fork on a task asks nothing in its brief (refuse_task_question): its notice leaves the questions out.
TASK_NOTICE = '\n'.join([
    _INTRO.replace(' and a form with the questions still open on it', ''),
    _SET,
    _SIDE,
    "- No question goes in your brief: you work on a task (below), and the user is asked only through the task's "
    'inbox.',
])


def notice(fork: dict | None) -> str:
    """The brief's notice for a session: a fork on a task gets the one without questions."""
    return TASK_NOTICE if fork and fork.get('task') else NOTICE


def path_of(place: Place, name: str) -> Path:
    return place.briefs_dir / f'{stem(name)}.json'


def check(data) -> str | None:
    """The first problem of a brief against the format, or None. Reads version 2 (written by this command) and
    version 1 (written by hand by sessions started before it)."""
    is_str = lambda v: isinstance(v, str)  # noqa: E731
    if not isinstance(data, dict):
        return 'not a JSON object'
    if data.get('version') not in (1, VERSION):
        return f'version is not 1 or {VERSION}'
    if not is_str(data.get('session')) or not data['session']:
        return 'session is not a name'
    if data['version'] == 1:
        text = data.get('brief')
        if not isinstance(text, dict) or not all(is_str(text.get(k)) for k in ('done', 'next')):
            return 'brief needs goal, done and next, as strings'
        if not isinstance(data.get('answered'), bool):
            return 'answered is not true or false'
    else:
        for key in ('done', 'next', 'updated'):
            if not is_str(data.get(key)):
                return f'{key} is not a string'
        if data.get('goal') is not None and not is_str(data['goal']):
            return 'goal is not a string'
        if data.get('read') is not None and not is_str(data['read']):
            return 'read is not a time'
    questions = data.get('questions')
    if not isinstance(questions, list):
        return 'questions is not a list'
    seen = set()
    for i, q in enumerate(questions):
        where = f'question {i + 1}'
        if not isinstance(q, dict):
            return f'{where} is not an object'
        if not is_str(q.get('id')) or not q['id']:
            return f'{where} has no id'
        if q['id'] in seen:
            return f'{where}: id {q["id"]} twice'
        seen.add(q['id'])
        if not is_str(q.get('text')) or not q['text'].strip():
            return f'{q["id"]} has no text'
        options = q.get('options')
        if options is not None:
            if not isinstance(options, list) or not options or not all(
                    isinstance(o, dict) and is_str(o.get('label')) and o['label'].strip()
                    and (o.get('detail') is None or is_str(o['detail'])) for o in options):
                return f'{q["id"]}: options need a label each'
        recommended = q.get('recommended')
        if recommended is not None and not (isinstance(recommended, int) and not isinstance(recommended, bool)
                                            and options and 0 <= recommended < len(options)):
            return f'{q["id"]}: recommended is not one of its options'
        for key in ('link', 'asked', 'answer', 'answered', 'delivered'):
            if q.get(key) is not None and not is_str(q[key]):
                return f'{q["id"]}: {key} is not a string'
        if q.get('side') is not None and not isinstance(q['side'], bool):
            return f'{q["id"]}: side is not true or false'
        if (q.get('answer') is None) != (q.get('answered') is None):
            return f'{q["id"]}: an answer comes with its time'
    return None


def from_v1(data: dict, written: str = '') -> dict:
    """A hand-written brief of version 1 as version 2: its text, its questions, all answered when it was; dated by
    `written` (the file's time) when it says nothing, so its date stays once the window answers it."""
    text = data['brief']
    out = {'version': VERSION, 'session': data['session'], 'goal': text.get('goal'),
           'done': text.get('done', ''), 'next': text.get('next', ''), 'updated': data.get('updated') or written,
           'questions': [dict(q) for q in data['questions']]}
    if data.get('answered'):
        out['read'] = out['updated'] or now_iso()
        out['questions'] = []
    return out


def read_file(path: str | os.PathLike) -> tuple[dict | None, str | None]:
    """(brief as version 2, None) or (None, the problem)."""
    try:
        data = json.loads(Path(path).read_text())
    except OSError as error:
        return None, f'cannot read: {error.strerror}'
    except json.JSONDecodeError as error:
        return None, f'not JSON: {error.msg} at line {error.lineno}'
    problem = check(data)
    if problem:
        return None, problem
    if data['version'] == 1:
        written = dt.datetime.fromtimestamp(Path(path).stat().st_mtime, dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
        return from_v1(data, written), None
    return data, None


def write(path: Path, data: dict) -> None:
    problem = check(data)
    if problem:
        raise ClaudeError(f'ws claude brief: not written, {problem}')
    temporary = path.with_name(f'.{path.name}.tmp-{os.getpid()}')
    temporary.write_text(json.dumps(data, indent=2, ensure_ascii=False) + '\n')
    os.replace(temporary, path)


def session_of(place: Place, registry: dict, key: str | None) -> tuple[str, str | None]:
    """(name, goal) of the session a brief command is about: `key` (name, id or prefix), else the one running it."""
    if key:
        # By the registry's name first: the window names the session, which may have no transcript yet.
        named = [i for i, f in registry['forks'].items() if f.get('name') == key]
        session_id = named[0] if len(named) == 1 else sessions.find(place, key).id
    else:
        session_id = place.env('CLAUDE_CODE_SESSION_ID')
        if not session_id:
            raise ClaudeError('ws claude brief: run it from inside a session, or name one with --session')
    name, goal, _, declared = bounds.of(place, session_id, registry)
    if not name:
        info = sessions.running(place).get(session_id)
        name = (info and sessions.live_name(info)) or None
    if not name:
        raise ClaudeError('ws claude brief: this session has no name; name it first (ws claude rename, or /rename)')
    return name, goal if declared else None


def load(path: Path, name: str) -> dict:
    if not path.exists():
        return {'version': VERSION, 'session': name, 'goal': None, 'done': '', 'next': '', 'updated': '',
                'questions': []}
    brief, problem = read_file(path)
    if problem:
        raise ClaudeError(f'ws claude brief: {path} is unreadable ({problem}); remove it to start a new one')
    brief['session'] = name
    return brief


def parse_option(text: str) -> dict:
    label, _, detail = text.partition('=')
    option = {'label': label.strip()}
    if detail.strip():
        option['detail'] = detail.strip()
    return option


def describe(brief: dict) -> str:
    lines = [f'{bold(brief["session"])}  {dim("updated " + (brief.get("updated") or "never"))}']
    for key in ('goal', 'done', 'next'):
        lines.append(f'  {key}: {brief.get(key) or dim("none")}')
    for q in brief['questions']:
        state = ''
        if q.get('answered'):
            state = f'  {style("answered" + (", delivered" if q.get("delivered") else ""), "36")}: {q["answer"]}'
        lines.append(f'  {q["id"]}{" (side)" if q.get("side") else ""}: {q["text"]}{state}')
        for i, o in enumerate(q.get('options') or []):
            mark = ' (recommended)' if q.get('recommended') == i else ''
            lines.append(f'      {i}. {o["label"]}{" - " + o["detail"] if o.get("detail") else ""}{mark}')
        if q.get('link'):
            lines.append(f'      read: {q["link"]}')
    if not brief['questions']:
        lines.append(f'  {dim("no question open")}')
    return '\n'.join(lines)


def read_many(files: list[str]) -> str:
    """For the window: each file checked, as JSON; one line, a list in the order given."""
    out = []
    for file in files:
        brief, problem = read_file(file)
        out.append({'file': file, 'ok': True, 'brief': brief} if brief else {'file': file, 'ok': False,
                                                                            'error': problem})
    return json.dumps(out, ensure_ascii=False)


def command(place: Place, registry: dict, args) -> str | None:
    """Runs a brief action but `read` (args from ws claude brief's parser); returns what it prints, if anything."""
    name, goal = session_of(place, registry, getattr(args, 'session', None))
    if args.action == 'ask':
        refuse_task_question(place, registry, name)
    path = path_of(place, name)
    with FileLock(path):
        brief = load(path, name)
        action = args.action
        if action == 'show':
            return json.dumps(brief, indent=2, ensure_ascii=False) if args.json else describe(brief)
        if action == 'set':
            if args.done is None and args.next is None:
                raise ClaudeError('ws claude brief set: give --done, --next or both')
            if args.done is not None:
                brief['done'] = args.done.strip()
            if args.next is not None:
                brief['next'] = args.next.strip()
            # The answers delivered were seen: the session acted on them in the turn this ends.
            brief['questions'] = [q for q in brief['questions'] if not q.get('delivered')]
            brief.pop('read', None)
        elif action == 'ask':
            last = max([brief.get('lastId', 0)] + [int(q['id'][1:]) for q in brief['questions']
                                                   if re.fullmatch(r'q\d+', q['id'])])
            question = {'id': f'q{last + 1}', 'text': args.text.strip(), 'asked': now_iso()}
            if args.option:
                question['options'] = [parse_option(o) for o in args.option]
            if args.recommend is not None:
                # By the option's label: a session counted an index from 1 and recommended the other choice (t6 8.2).
                # A label that is not an option is kept as -1, which the format check refuses.
                labels = [o['label'] for o in question.get('options', [])]
                question['recommended'] = labels.index(args.recommend) if args.recommend in labels else -1
            if args.link:
                question['link'] = args.link
            if args.side:
                question['side'] = True
            brief['questions'].append(question)
            brief['lastId'] = last + 1
            brief.pop('read', None)
        elif action == 'drop':
            # In any case: a session wrote `Q6` for the `q6` that ask printed (1.27).
            ids = [i.lower() for i in args.ids]
            missing = [i for i in ids if i not in {q['id'] for q in brief['questions']}]
            if missing:
                raise ClaudeError(f'ws claude brief drop: no question {", ".join(missing)}')
            brief['questions'] = [q for q in brief['questions'] if q['id'] not in ids]
        elif action == 'answer':
            return answer(path, brief, args.answers)
        elif action == 'delivered':
            now = now_iso()
            for q in brief['questions']:
                if q['id'] in args.ids and q.get('answered'):
                    q['delivered'] = now
            write(path, brief)
            return None
        elif action == 'seen':
            brief['read'] = now_iso()
            write(path, brief)
            return None
        brief['goal'] = goal
        brief['updated'] = now_iso()
        write(path, brief)
        if action == 'ask':
            return brief['questions'][-1]['id']
        return f'brief of {name}: {sum(not q.get("answered") for q in brief["questions"])} question(s) open'


def refuse_task_question(place: Place, registry: dict, name: str) -> None:
    """The user is asked only through a task's inbox (ADR 0003, D5): refuses every question of a fork on a task,
    `--side` included, with what its role runs instead: the lead `ws task inbox add`, a worker SendMessage to the
    lead."""
    fork = next((f for f in registry['forks'].values() if f.get('name') == name and f.get('task')), None)
    if not fork:
        return
    task, subtask = fork['task'], fork.get('subtask') or ''
    said = f"ws claude brief ask: {name} works on the task {task}, and the user is asked only through the task's inbox"
    if subtask:
        lead = lead_of(place, task)
        to = f'SendMessage to {lead}' if lead else f"SendMessage to the lead's name, from ws task show {task}"
        raise ClaudeError(f'{said}. A worker never asks the user: send the question to the lead ({to}), who answers it '
                          'or puts it in the inbox.')
    raise ClaudeError(f'{said}: ws task inbox add {task} --type <gate|contract|decision-batch|criterion|approval> '
                      '--title '
                      f'"<the question>" --text "<what it asks>". A question outside a gate becomes a decision '
                      f'(ws task decision add {task} ...) that goes in one decision-batch.')


def lead_of(place: Place, task: str) -> str:
    """The lead named in the task's task.md, '' when the task or its lead cannot be read."""
    from ..task import TaskError, store
    try:
        return store.read(store.find(place, task).file)[0].get('lead') or ''
    except (TaskError, OSError, ValueError):
        return ''


def answer(path: Path, brief: dict, given_json: str) -> str:
    """From the window: '{"<id>": {"text": "<question as shown>", "answer": "<text>"}}'. A question reworded or
    dropped meanwhile is skipped, so an answer never lands on a question it was not for."""
    try:
        answers = json.loads(given_json)
    except json.JSONDecodeError as error:
        raise ClaudeError(f'ws claude brief answer: --answers is not JSON ({error.msg})')
    if not isinstance(answers, dict):
        raise ClaudeError('ws claude brief answer: --answers is not a JSON object')
    recorded, now = [], now_iso()
    for q in brief['questions']:
        given = answers.get(q['id'])
        if isinstance(given, dict) and given.get('text') == q['text'] and isinstance(given.get('answer'), str):
            q.update(answer=given['answer'], answered=now)
            q.pop('delivered', None)
            recorded.append(q['id'])
    skipped = [i for i in answers if i not in recorded]
    brief['read'] = now
    write(path, brief)
    return json.dumps({'recorded': recorded, 'skipped': skipped, 'file': str(path)})


def move(place: Place, old: str, new: str) -> Path | None:
    """Moves a renamed session's brief to its new name and rewrites its `session`; returns the new path, or None."""
    source, target = path_of(place, old), path_of(place, new)
    if not source.exists() or target.exists():
        return None
    with FileLock(source):
        try:
            data = json.loads(source.read_text())
        except (OSError, json.JSONDecodeError):
            data = None
        if isinstance(data, dict):
            data['session'] = new
            target.write_text(json.dumps(data, indent=2, ensure_ascii=False) + '\n')
            source.unlink()
        else:
            os.rename(source, target)
    lock_path(source).unlink(missing_ok=True)
    return target
