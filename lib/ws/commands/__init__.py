"""The commands written in Python: name -> (module, the summary `ws help` shows).

A command not listed here is still the executable `lib/ws/ws-<name>`, run as it was before the port.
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
    'document': ('ws.commands.document', 'place a new document as its role says, or move one with every link to it '
                                         'rewritten'),
    'status': ('ws.commands.status', "what is not committed or not pushed in the workspace's repository; on the "
                                     "instance, in every workspace's too"),
    'activate': ('ws.commands.activate', 'open a shell in a workspace (its env.sh loaded, if it has one); from an '
                                         'activated shell, replace it'),
    'deactivate': ('ws.commands.deactivate', 'leave the activated shell (exit, Ctrl-D)'),
    'manifest': ('ws.commands.manifest', 'choose the packages of the workspace (.ws/manifest); packages/ follows it'),
    'package': ('ws.commands.package', "make a package in the workspace's src/: ws package new <name> "
                                       '[--kind <kind>]'),
    'workspace': ('ws.commands.workspace', 'make a workspace: ws workspace new <name> --kind <kind>'),
}
