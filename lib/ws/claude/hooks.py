"""The hooks Claude Code runs: each reads the hook's event (JSON on stdin) and returns the JSON it prints, or None to
say nothing. `peers --hook` runs at SessionStart and on every prompt (UserPromptSubmit), so it stays quiet unless
something changed; `request --hook` and `refresh --hook` run at SessionStart. None of them speaks during an
entrypoint's setup (WS_SETUP): every fork would inherit what was said then.
"""
from __future__ import annotations

import json

from . import bounds, names, peers
from .briefs import notice as brief_notice
from .place import Place
from .registry import entry_ids, is_done, load

FORK_NOTICE = ('A new session for other work: `ws claude fork <entrypoint> <topic> --goal "<one line>"` writes its '
               'handoff, which the window offers at once, so give the whole brief in the same call: '
               '`--prompt -` with the text on stdin, or a file written first and passed with `--handoff <file>`; '
               'never fill the handoff in afterwards.')


def event_of(place: Place, stdin: str) -> dict | None:
    """The hook's event, or None when the hook must say nothing (a setup, or stdin that is not JSON)."""
    if place.env('WS_SETUP'):
        return None
    try:
        return json.loads(stdin)
    except json.JSONDecodeError:
        return None


def output(event_name: str, text: str) -> str:
    return json.dumps({'hookSpecificOutput': {'hookEventName': event_name, 'additionalContext': text}})


def on_peers(place: Place, stdin: str) -> str | None:
    """Tells a session its name, bounds, goal and peers: all of it at SessionStart, with the brief's and fork's
    instructions; on a prompt only when its peers, their goals or their bounds changed, or while its own are not
    declared. Also takes a /rename (names.sync) and gives the session's shell its name (names.export). A fork with
    a task also gets WS_TASK and WS_SUBTASK in its shell and, at SessionStart, its task, subtask and open inbox items
    (ws.task.session)."""
    event = event_of(place, stdin)
    if not isinstance(event, dict):
        return None
    registry = load(place.registry_file)
    session_id, name = event.get('session_id'), event.get('hook_event_name', 'SessionStart')
    if not session_id or session_id in entry_ids(registry):
        return None
    refused = names.sync(place, registry).get(session_id)
    names.export(place, session_id, registry)
    from ..task import session as task_session
    task_session.export(place, registry['forks'].get(session_id))
    # A refused /rename is said once, not on every prompt after it.
    state_dir = place.peers_state
    said_refused = state_dir / f'{session_id}.rename'
    if refused and said_refused.exists() and said_refused.read_text() == refused:
        refused = None
    elif refused:
        state_dir.mkdir(parents=True, exist_ok=True)
        said_refused.write_text(refused)
    if is_done(registry['forks'].get(session_id)):
        return output(name, bounds.DONE_NOTICE)
    text, found = peers.describe(place, session_id, registry)
    if name == 'SessionStart':
        text += '\n' + brief_notice(registry['forks'].get(session_id)) + '\n' + FORK_NOTICE
        on_task = task_session.start_context(place, session_id, registry)
        if on_task:
            text += '\n\n' + on_task
    # On each prompt, speak only when the set of peers, their goals or their bounds changed.
    fingerprint = json.dumps([[p['id'], p['goal'], p['paths']] for p in found])
    state = state_dir / session_id
    if name == 'UserPromptSubmit' and state.exists() and state.read_text() == fingerprint:
        # Peers unchanged: say nothing, unless the session still runs on inherited bounds or no goal, or its
        # /rename was refused.
        said = [line for line in (refused, bounds.nag(place, session_id, registry)) if line]
        return output(name, '\n'.join(said)) if said else None
    state_dir.mkdir(parents=True, exist_ok=True)
    state.write_text(fingerprint)
    if name == 'UserPromptSubmit':
        text = 'The sessions running alongside you changed.\n' + text
    if refused:
        text = refused + '\n' + text
    return output(name, text)


def on_requests(place: Place, stdin: str) -> str | None:
    """SessionStart: hands a session the requests left for it."""
    from .requests import for_start
    event = event_of(place, stdin)
    if not isinstance(event, dict) or not event.get('session_id'):
        return None
    text = for_start(place, event['session_id'])
    return output(event.get('hook_event_name', 'SessionStart'), text) if text else None


def on_documents(context) -> str | None:
    """SessionStart (`ws document --session-hook`): the warning, to the session and the user, when the role skills
    find no document kinds around the workspace (ws.documents.kinds.missing)."""
    from ..documents import kinds
    from ..workspace import Workspaces
    resolved = Workspaces(context).resolve()
    text = kinds.missing(context, resolved.workspace) if resolved else None
    if not text:
        return None
    return json.dumps({'systemMessage': text, 'hookSpecificOutput': {'hookEventName': 'SessionStart',
                                                                     'additionalContext': text}})


def on_refresh(place: Place, stdin: str) -> str | None:
    """SessionStart: tells a fork its entrypoint waits for a refresh."""
    from .entrypoints import for_start
    event = event_of(place, stdin)
    if not isinstance(event, dict):
        return None
    text = for_start(place, event.get('session_id'))
    return output('SessionStart', text) if text else None
