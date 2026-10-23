"""Smoke: a few read-only commands on this machine's own ~/ws, through the checkout's bin/ws.

Run by the job `smoke` (`ws ci --all`); skipped on a machine without an instance at ~/ws.
"""
import json
import os
import statistics
import subprocess
import sys
import time
from pathlib import Path

import pytest

TOOL = Path(__file__).resolve().parent.parent.parent
HOME = Path(os.environ.get('WS_SMOKE_HOME') or Path.home())
WS = HOME / 'ws'
# The dispatcher's budget on a hook command: at most this much over the bare script. An absolute time (0.08 s before
# the port) varies with the machine's load; the difference between two runs side by side does not.
OVERHEAD_SECONDS = 0.01

pytestmark = [pytest.mark.smoke,
              pytest.mark.skipif(not (WS / '.ws' / 'config').is_file(), reason='no instance at ~/ws')]


def ws(*args, stdin=''):
    env = {key: value for key, value in os.environ.items() if not key.startswith('WS_') and key not in (
        'CLAUDE_PROJECT_DIR', 'PYTHONPATH')}
    return subprocess.run([sys.executable, str(TOOL / 'bin' / 'ws'), *args], input=stdin, capture_output=True,
                          text=True, env=env, cwd='/')


def describe_this_machine():
    def it_lists_the_instance_and_its_workspaces():
        done = ws('ls')
        assert done.returncode == 0
        assert done.stdout.splitlines()[0].split() == ['NAME', 'KIND', 'GROUP', 'PATH', 'ACTIVE']
        assert any(line.split()[3] == '~/ws' for line in done.stdout.splitlines()[1:])

    def it_reads_each_workspaces_root():
        for line in ws('ls').stdout.splitlines()[1:]:
            name = line.split()[0]
            assert Path(ws('-C', name, 'config', 'workspace.root').stdout.strip()).is_dir(), name

    def it_lists_the_sessions_as_json():
        listing = json.loads(ws('-C', str(WS), 'claude', 'list', '--json', '--all').stdout)
        assert {'version', 'workspaces'} <= set(listing)

    def it_adds_almost_nothing_to_the_hook_command():
        env = {key: value for key, value in os.environ.items() if key != 'PYTHONPATH'}
        bare = [sys.executable, str(TOOL / 'lib' / 'ws' / 'ws-claude'), 'peers', '--hook']
        through_ws, alone = [], []
        for _ in range(9):
            start = time.perf_counter()
            assert ws('-C', str(WS), 'claude', 'peers', '--hook', stdin='{}').returncode == 0
            through_ws.append(time.perf_counter() - start)
            start = time.perf_counter()
            subprocess.run(bare, input='{}', capture_output=True, text=True, cwd='/',
                           env=dict(env, WS_TARGET=str(WS), WS_TOOL=str(TOOL), WS_HOME=str(WS)))
            alone.append(time.perf_counter() - start)
        assert statistics.median(through_ws) - statistics.median(alone) < OVERHEAD_SECONDS
