"""The commands written in Python: name -> (module, the summary `ws help` shows).

Every command of the package is listed here; `ws.cli` still runs an executable `lib/ws/ws-<name>` for a name not
listed, and the package ships none.
"""

COMMANDS = {
    'ls': ('ws.commands.ls', 'list the workspaces (found through ws.search, default ~/ws/ itself, ~/ws/*/ and '
                             '~/ws/*/*/)'),
    'config': ('ws.commands.config', "read or change settings: the workspace's (.ws/config) or, with --global, "
                                     'those of ws itself'),
    'ide': ('ws.commands.ide', 'open a workspace in VS Code'),
    'exec': ('ws.commands.exec', "run a command in a workspace's environment"),
    'ci': ('ws.commands.ci', 'run the checks of the workspace and of the ws package'),
    'claude': ('ws.claude.cli', "manage the workspace's Claude Code sessions (entrypoints, forks, context)"),
    'task': ('ws.task.cli', 'tasks above forks: subtasks, decisions, and the inbox the user approves at gates'),
    'document': ('ws.commands.document', 'place a new document as its role says, or move one with every link to it '
                                         'rewritten'),
    'status': ('ws.commands.status', "what is not committed or not pushed in the workspace's repository; on the "
                                     "instance, in every workspace's too"),
    'activate': ('ws.commands.activate', 'open a shell in a workspace (its env.sh loaded, if it has one); from an '
                                         'activated shell, replace it'),
    'deactivate': ('ws.commands.deactivate', 'leave the activated shell (exit, Ctrl-D)'),
    'bootstrap': ('ws.commands.bootstrap', 'make this machine and a workspace ready: ws, its completion and '
                                           'templates, then the workspace (cloned first from a URL)'),
    'manifest': ('ws.commands.manifest', 'choose the packages of the workspace (.ws/manifest); packages/ follows it'),
    'package': ('ws.commands.package', "make a package in the workspace's src/: ws package new <name> "
                                       '[--kind <kind>]'),
    'workspace': ('ws.commands.workspace', 'make a workspace: ws workspace new <name> --kind <kind>'),
    'housekeeping': ('ws.commands.housekeeping', "check the active workspace's layout; fix what is mechanical, list "
                                                 'the rest'),
}
