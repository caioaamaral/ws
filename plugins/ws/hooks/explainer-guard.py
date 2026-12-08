#!/usr/bin/env python3
"""PreToolUse hook on every tool: the explainer (`ws:explainer`, run by `ws task ask`) reads only (ADR 0003, D10).

The explainer is told apart by the `agent_type` Claude Code adds to a tool call made inside a subagent, or by
`WS_EXPLAINER` in the environment, which `ws task ask` sets on the `claude -p --agent ws:explainer` it starts (a
session's main agent has no `agent_type`). For it, every tool but Read, Grep and Glob is refused (exit 2, the reason
on stderr), whatever `--tools` said; and a Read, Grep or Glob of another ask (`inbox/<item>/asks/`), of the sessions'
messages (`.ws/agents/`) or of a transcript (`~/.claude/projects/`) is refused too, since its answer comes from the
code and the task's own files. Every other session and subagent passes untouched.
"""
import json
import os
import re
import sys

AGENT = 'ws:explainer'
READERS = ('Read', 'Grep', 'Glob')
KEPT_OUT = re.compile(r'(?:^|/)(?:inbox/[^/]+/asks(?:/|$)|\.ws/agents(?:/|$)|\.claude/projects(?:/|$))')


def is_explainer(event, environ):
    return event.get('agent_type') == AGENT or bool(environ.get('WS_EXPLAINER'))


def paths(tool_input):
    """The paths and patterns a Read, Grep or Glob names."""
    found = [tool_input.get(key) for key in ('file_path', 'path', 'pattern', 'glob')]
    return [str(p) for p in found if p]


def decide(event, environ):
    """None when the call may go on, else the reason it is refused."""
    if not is_explainer(event, environ):
        return None
    tool = event.get('tool_name') or ''
    if tool not in READERS:
        return (f'the explainer only reads (Read, Grep, Glob); {tool or "this tool"} is refused. Answer the question '
                'from the code and the task\'s files, citing file:line, and suggest no change.')
    given = event.get('tool_input') or {}
    for path in paths(given):
        if tool == 'Grep' and path == given.get('pattern'):
            continue   # a regex searched for, not a place
        if KEPT_OUT.search(path.replace(os.sep, '/')):
            return (f'{path} is not the explainer\'s to read: other asks, the sessions\' messages and transcripts stay '
                    'out of an answer. Read the code and the task\'s own files.')
    return None


def main():
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return 0
    why = decide(event, os.environ)
    if why:
        print(f'ws explainer guard: {why}', file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
