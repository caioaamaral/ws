"""mdquill's table of documents, as ws document keeps it: each workspace's in its own scope, `.ws/mdquill/`
(`documents.tsv`, which only mdquill writes). A document ws writes gets its row there (`mdquill write
--config-dir`). One it moves takes its row along in the table that holds it (`mdquill retrack`); when that table does not cover the new
place, the row moves to the new workspace's table (`mdquill mark` there, then `mdquill drop`), with a new id and the
origin `marked`, since mdquill keeps a row inside its scope. A file with no row, made by hand, moves without one,
and without mdquill installed the rows are left as they are.
"""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

from ..config import ConfigFile
from ..context import Context
from ..workspace import Workspaces

MDQUILL_DIR = '.ws/mdquill'
ELSEWHERE = re.compile(r"`mdquill mark .+ (\S+)` in its new scope")
OLDER = 'mdquill is older than ws needs (it has no table of documents, or no --config-dir): update it'


def scope(root: Path) -> Path:
    """The scope a workspace's rows go to."""
    return root / MDQUILL_DIR


def user_config(context: Context) -> Path:
    """mdquill's user config, where `[lookup] dirs` says which folder names a scope may have."""
    env = context.environ
    home = env.get('MDQUILL_HOME') or Path(env.get('XDG_CONFIG_HOME') or context.user_home / '.config') / 'mdquill'
    return Path(home) / 'config'


def looked_for(context: Context) -> bool:
    """Whether mdquill's walk up from a document finds a workspace's scope (`ws bootstrap` sets it)."""
    return MDQUILL_DIR in (ConfigFile(user_config(context), strict=False).get('lookup.dirs') or '').split()


def older(out: subprocess.CompletedProcess) -> bool:
    """An mdquill from before the table or `--config-dir`: its parser refuses the command or the option."""
    return out.returncode == 2 and ('invalid choice' in out.stderr or 'unrecognized arguments' in out.stderr)


def _mdquill(context: Context, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(['mdquill', *args], capture_output=True, text=True, env=context.environ)


def follow(context: Context, old: Path, new: Path) -> str | None:
    """Move old's row, if it has one, to the file now at new; what went wrong, or None."""
    if not shutil.which('mdquill', path=context.environ.get('PATH')):
        return None
    out = _mdquill(context, 'retrack', str(old), str(new))
    if out.returncode == 0 or 'has no row in' in out.stderr:
        return None
    if older(out):
        return OLDER
    elsewhere = ELSEWHERE.search(out.stderr)
    workspace = Workspaces(context).holding(str(new)) if elsewhere else None
    if workspace:
        there = scope(workspace.root)
        there.mkdir(parents=True, exist_ok=True)
        for args in (['mark', str(new), elsewhere.group(1), '--config-dir', str(there)], ['drop', str(old)]):
            out = _mdquill(context, *args)
            if out.returncode:
                break
        else:
            return None
    return f'{context.shown(old)}: its row in mdquill\'s table did not follow it: {out.stderr.strip()}'
