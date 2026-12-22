"""`ws claude fork` and `resume`: a session started from an entrypoint, named <entrypoint>:<topic>, and an old one
resumed. Both end by replacing ws with Claude Code (an Exec the cli runs); inside a session, fork writes a handoff
instead, since a session cannot open an interactive Claude Code in its own place.
"""
from __future__ import annotations

import shlex
import uuid
from pathlib import Path

from . import events, handoffs, inbox, requests, sessions
from ..lib import frontmatter
from ..lib.files import FileLock, atomic_write, blob_hash, line_count
from .entrypoints import describe_requests, refresh
from .names import fork_name
from .place import ClaudeError, Place
from .registry import load, lock, save
from .text import first_line, local_now, now_iso, style


class Exec:
    """What replaces ws: `argv` run in `cwd`, with `environ` added to the environment; `said` printed first."""

    def __init__(self, argv: list[str], cwd: Path, environ: dict[str, str], said: list[str]):
        self.argv, self.cwd, self.environ, self.said = argv, cwd, environ, said


def check_claude_args(extra: list[str]) -> None:
    """Arguments ws does not know go to claude, but a sentence after the topic is a prompt given by accident: it
    would reach claude unrecorded. Refuses a first extra argument that is not an option, and two plain words in a
    row (an option takes at most one value)."""
    plain = [not arg.startswith('-') for arg in extra]
    if plain[:1] == [True] or any(a and b for a, b in zip(plain, plain[1:])):
        raise ClaudeError('ws claude: fork takes the first message with --prompt "<text>" (or --handoff <file>), not '
                          'as an extra argument')


def inside_session(place: Place) -> bool:
    """True when run by a Claude Code session (it sets CLAUDE_CODE_SESSION_ID), outside an entrypoint setup."""
    return bool(place.env('CLAUDE_CODE_SESSION_ID')) and not place.env('WS_SETUP')


def start_line(place: Place, args, handoff: Path | None) -> str:
    """The exact line that starts this fork from any shell: `ws -C <workspace> claude fork ... --start`. `--start`
    makes it start Claude even when the shell it runs in belongs to a session."""
    words = ['ws', '-C', str(place.root), 'claude', 'fork', args.entrypoint, args.topic]
    for flag, value in (('--name', args.name), ('--goal', args.goal),
                        ('--handoff', place.short_rel(handoff) if handoff else None), ('--prompt', args.prompt)):
        if value:
            words += [flag, value]
    if args.paths:
        words += ['--paths'] + args.paths
    words += handoffs.task_words({'task': task_arg(args), 'subtask': getattr(args, 'subtask', None),
                                  'lead': getattr(args, 'lead', False)})
    words += args.claude_args + ['--start']
    return ' '.join(shlex.quote(word) for word in words)


def task_arg(args) -> str | None:
    return getattr(args, 'task', None)


def free_topic(place: Place, entrypoint: str, entry: dict, topic: str, registry: dict) -> str:
    """A task fork's default topic, numbered (`-2`, `-3`...) while forks that are all done hold its name, so the
    next fork on a subtask (or the next lead) gets a name of its own. A fork never started gives its name up, and one
    not done keeps it, for the refusal that follows."""
    unstarted = set(sessions.unstarted_forks(place, registry))

    def holders(candidate: str) -> list[dict]:
        name = fork_name(entrypoint, entry, candidate)
        return [f for sid, f in registry['forks'].items() if f.get('name') == name and sid not in unstarted]

    candidate, number = topic, 1
    while (held := holders(candidate)) and all(f.get('status') == 'done' for f in held):
        number += 1
        candidate = f'{topic}-{number}'
    return candidate


def fork(place: Place, args, confirm, say) -> Exec | list[str]:
    """Starts a fork (an Exec), or returns the lines to print: the start line (--print), or the handoff written
    from inside a session. `confirm` asks the user a yes or no; `say` prints a line at once."""
    check_claude_args(args.claude_args)
    if args.prompt is not None and not args.prompt.strip():
        raise ClaudeError('ws claude: --prompt is empty')
    registry = load(place.registry_file)
    entry = registry['entrypoints'].get(args.entrypoint)
    if not entry:
        names = ', '.join(sorted(registry['entrypoints'])) or 'none'
        raise ClaudeError(f'ws claude: no entrypoint {args.entrypoint} (have: {names})')
    handoff = None
    if args.handoff:
        handoff = (place.root / args.handoff).resolve() if not Path(args.handoff).is_absolute() else Path(args.handoff)
        if not handoff.is_file():
            raise ClaudeError(f'ws claude: no handoff {args.handoff}')
    written_goal, written_paths = handoffs.defaults(place, handoff) if handoff else (None, None)
    if handoff and not task_arg(args):
        args.task, args.subtask, args.lead = handoffs.task_defaults(handoff)
    from ..task import session as task_session
    on_task = task_session.prepare(place, task_arg(args), getattr(args, 'subtask', None),
                                   bool(getattr(args, 'lead', False)), registry)
    if not args.topic:
        if not on_task:
            raise ClaudeError('ws claude: fork needs a topic (only a fork with --task names itself)')
        args.topic = on_task.topic if args.name else free_topic(place, args.entrypoint, entry, on_task.topic, registry)
    name = args.name or fork_name(args.entrypoint, entry, args.topic)
    unstarted = {sid for sid, f in sessions.unstarted_forks(place, registry).items() if f.get('name') == name}
    if name in {f.get('name') for sid, f in registry['forks'].items() if sid not in unstarted}:
        raise ClaudeError(f'ws claude: a session named {name} exists; resume it with: ws claude resume {name}')
    goal = args.goal or written_goal or (handoffs.goal_of(handoff) if handoff else None) or (
        first_line(args.prompt, 100) if args.prompt else None) or (on_task.goal if on_task else None)
    if args.print:
        return [start_line(place, args, handoff)]
    # The printed command leaves them to the handoff, read again when it runs.
    args.paths = args.paths or written_paths
    # Asked from inside a session: write a handoff for the user (or a ws window) to start, since a session cannot
    # open an interactive Claude Code in its own place. --start overrides; setups never get here.
    if inside_session(place) and not args.start:
        lines = write_handoff(place, args, name, goal, handoff, entry, registry)
        # The lead's fork is offered: the task's folder is the lead's from now on, not the writer's.
        return lines + (task_session.hand_over(place, on_task.task) if on_task and on_task.lead else [])
    if entry.get('refresh_requests'):
        say(style(describe_requests(args.entrypoint, entry['refresh_requests']), '33'))
        if confirm('refresh it before forking?'):
            refresh(place, [args.entrypoint], say)
            registry = load(place.registry_file)
            entry = registry['entrypoints'][args.entrypoint]
    first_message = []
    if handoff:
        first_message.append(f'Read `{place.short_rel(handoff)}` and follow it.')
    if args.prompt:
        first_message.append(args.prompt)
    if on_task:
        from .bounds import entry_paths
        args.paths = task_session.bounds(on_task, place, entry_paths(entry, place.root), args.paths)
    session_id = str(uuid.uuid4())
    record = {'name': name, 'entrypoint': args.entrypoint, 'created': local_now()}
    if goal:
        record['goal'] = goal
    if args.paths:
        record['paths'] = args.paths
    if on_task:
        record.update(task=on_task.task.id, subtask=on_task.subtask or '')
    if handoff:
        record['handoff'] = place.short_rel(handoff)
    if args.prompt:
        record['prompt'] = args.prompt
    said = []
    with lock(place.registry_file):
        # Loaded again under the lock: another command may have saved since (or the refresh above).
        registry = load(place.registry_file)
        unstarted = {sid for sid, f in sessions.unstarted_forks(place, registry).items() if f.get('name') == name}
        if name in {f.get('name') for sid, f in registry['forks'].items() if sid not in unstarted}:
            raise ClaudeError(f'ws claude: a session named {name} was made meanwhile; resume it with: '
                              f'ws claude resume {name}')
        for sid in unstarted:
            del registry['forks'][sid]
            events.queue('rm', place.root, session=sid, name=name, started=False)
            said.append(f'dropped the fork {name} ({sid[:8]}), quit before its first message')
        registry['forks'][session_id] = record
        save(registry, place.registry_file)
    if on_task:
        task_session.record(on_task, name, registry)
        if on_task.lead:
            said += task_session.hand_over(place, on_task.task)
    # The handoff's version as written, before ws marks it started (which changes it).
    handoff_version = blob_hash(handoff) if handoff else None
    if handoff:
        handoffs.mark_started(place, handoff)
    # The fork copies its entrypoint's transcript as it is now: those lines are inherited, the rest its own.
    events.write('fork', place.root, session=session_id, name=name, entrypoint=args.entrypoint,
                 entrypoint_session=entry['id'], handoff=place.short_rel(handoff) if handoff else None,
                 handoff_version=handoff_version, goal=goal, paths=args.paths,
                 inherited_lines=line_count(place.project / f"{entry['id']}.jsonl"))
    channel, environ = inbox.channel_args(place, session_id)
    environ.update(task_session.environ(record))
    argv = (['claude'] + channel + ['--resume', entry['id'], '--fork-session', '--session-id', session_id, '-n', name]
            + args.claude_args + (['\n\n'.join(first_message)] if first_message else []))
    return Exec(argv, place.root, environ, said)


def write_handoff(place: Place, args, name: str, goal: str | None, handoff: Path | None, entry: dict,
                  registry: dict) -> list[str]:
    """Asked from inside a session: writes a handoff for the new fork (or adds the fork's fields to the one given
    with --handoff) and returns the lines that give the command that starts it, for the user or a ws window. The
    handoff is offered as soon as it is written, so it must be whole then: the brief comes with --prompt or
    --handoff, never after."""
    if not handoff and not args.prompt:
        raise ClaudeError('ws claude: inside a session, fork writes a handoff that a ws window offers at once; give '
                          'its whole brief now: --prompt "<text>" (--prompt - reads stdin), or write the file first '
                          'and pass --handoff <file>. Never fill the handoff in afterwards.')
    asker = requests.caller(place, registry)
    fields_new = {'from': asker['name'] if asker else None, 'for': name, 'entrypoint': args.entrypoint,
                  'topic': args.topic, 'goal': goal, 'paths': args.paths or [], 'asked': now_iso(),
                  'state': 'pending'}
    if task_arg(args):
        fields_new.update(task=task_arg(args), subtask=getattr(args, 'subtask', None) or None,
                          lead=bool(getattr(args, 'lead', False)))
    if handoff:
        path = handoff
        with FileLock(path):
            fields, body = frontmatter.read(path.read_text())
            if fields.get('for') and fields.get('state') in ('pending', 'taken'):
                raise ClaudeError(f"ws claude: {place.short_rel(path)} already asks for {fields['for']} "
                                  f"({fields['state']})")
            for key in ('reason', 'taken', 'taken_by', 'started', 'declined'):
                fields.pop(key, None)
            fields.update(fields_new)
            if args.prompt:
                body = body.rstrip('\n') + f'\n\n{args.prompt}\n'
            atomic_write(path, frontmatter.write(fields, body, handoffs.FIELDS))
    else:
        path = handoffs.folder(place) / handoffs.file_name(entry, args.topic)
        legacy = place.root / handoffs.LEGACY / path.name
        if legacy.exists() and legacy != path:
            path = legacy
        if path.exists():
            raise ClaudeError(f'ws claude: the handoff {place.short_rel(path)} exists; give another topic, or start '
                              f'from it with --handoff {place.short_rel(path)}')
        body = f"# Handoff: {goal or name}\n\n{args.prompt or goal or ''}\n"
        atomic_write(path, frontmatter.write(fields_new, body, handoffs.FIELDS))
    command = handoffs.start_command(place, fields_new, path)
    return [f'wrote the handoff {place.short_rel(path)} for the new session {name}: this runs inside a Claude Code '
            'session, so it does not start here. A ws window offers to start it; otherwise give the user this '
            'command:', f'  {command}']


def resume(place: Place, key: str, claude_args: list[str]) -> Exec:
    from ..task.session import environ as task_environ
    session = sessions.find(place, key)
    events.write('resume', place.root, session=session.id, name=session.name)
    channel, environ = inbox.channel_args(place, session.id)
    environ.update(task_environ(load(place.registry_file)['forks'].get(session.id)))
    return Exec(['claude'] + channel + ['--resume', session.id] + claude_args, Path(session.cwd or place.root),
                environ, [])
