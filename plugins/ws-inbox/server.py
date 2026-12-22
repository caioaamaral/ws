"""The MCP server of the ws-inbox plugin: the ws inbox (`ws claude inbox`) in a session `ws claude fork` or `resume`
started with this channel, an idle server in any other.

Claude Code starts it in every session that has the plugin. ws says which session the inbox is for in the
environment, which the programs of that session inherit, another Claude Code among them: so the inbox runs only when
the Claude Code that started this server is the process ws turned into (WS_INBOX_CLAUDE). Anywhere else it would take
the requests of a session it is not in.
"""
import json
import os
import sys


def inbox(environ, parent):
    """The command of the session's inbox, or None where there is none to run."""
    tool, root, session = (environ.get(name) for name in ('WS_TOOL', 'WS_INBOX_ROOT', 'WS_INBOX_SESSION'))
    if not (tool and root and session) or environ.get('WS_INBOX_CLAUDE') != str(parent):
        return None
    return [os.path.join(tool, 'bin', 'ws'), '-C', root, 'claude', 'inbox', session]


def idle(stdin, stdout):
    """Answers the handshake with nothing to offer, until stdin closes."""
    for text in stdin:
        try:
            message = json.loads(text)
        except ValueError:
            continue
        if not isinstance(message, dict) or message.get('id') is None:
            continue
        answer = {'jsonrpc': '2.0', 'id': message['id']}
        if message.get('method') == 'initialize':
            answer['result'] = {
                'protocolVersion': (message.get('params') or {}).get('protocolVersion', '2024-11-05'),
                'capabilities': {}, 'serverInfo': {'name': 'ws-inbox', 'version': '1'}}
        elif message.get('method') == 'ping':
            answer['result'] = {}
        else:
            answer['error'] = {'code': -32601, 'message': f"no method {message.get('method')}"}
        stdout.write(json.dumps(answer) + '\n')
        stdout.flush()


if __name__ == '__main__':
    command = inbox(os.environ, os.getppid())
    if command:
        os.execv(command[0], command)
    idle(sys.stdin, sys.stdout)
