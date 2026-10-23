"""The workspaces' documents: markdown read (`markdown`), placed by their roles (`write`), moved with every link to
them rewritten (`move`), and the git and mdquill setup `ws bootstrap` runs (`setup`)."""

INSTALL = {'mdtrack': 'uv tool install git+https://github.com/caioaamaral/mdtrack',
           'mdtrailer': 'uv tool install git+https://github.com/caioaamaral/mdtrailer'}


class DocumentError(Exception):
    """What ws document refuses or fails at; the message is the one line the command prints."""
