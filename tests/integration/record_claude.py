"""Records what `ws claude` printed before the port, case by case (claude_world.CASES), into recorded/claude/.

Run once, on the script as it was before the port: git show 68b2cde:lib/ws/ws-claude > <script>, then
python3 tests/integration/record_claude.py <script> [<scratch>]. Each case runs in a fresh world under <scratch>
(default: a temporary folder; not under a workspace, whose CLAUDE.md `context` would list), with the clock stopped
at NOW.
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent), str(HERE.parent.parent / 'lib')]

import claude_world as world  # noqa: E402
from conftest import make_workspace  # noqa: E402

# The script's clock stopped at NOW (time.time, datetime.now and date.today), and PID alive.
LAUNCH = f'''
import datetime, os, sys, time, types
NOW = {world.NOW}
time.time = lambda: NOW
kill = os.kill
os.kill = lambda pid, signal: None if pid == {world.PID} else kill(pid, signal)
class Clock(datetime.datetime):
    @classmethod
    def now(cls, tz=None):
        return cls.fromtimestamp(NOW, tz)
class Day(datetime.date):
    @classmethod
    def today(cls):
        return cls.fromtimestamp(NOW)
fake = types.ModuleType('datetime')
fake.__dict__.update(datetime.__dict__)
fake.datetime, fake.date = Clock, Day
sys.modules['datetime'] = fake
import runpy
script = sys.argv[1]
sys.argv = [script] + sys.argv[2:]
runpy.run_path(script, run_name='__main__')
'''


def instance(home: Path) -> None:
    ws = home / 'ws'
    make_workspace(ws, 'hub-1', 'instance', extra='[workspace "robots-sim"]\n\tpath = robots/robots-sim\n'
                                                 '[workspace "renderer"]\n\tpath = renderer\n')
    make_workspace(ws / 'robots' / 'robots-sim', 'robots-sim', 'autoproj', 'robots')
    make_workspace(ws / 'renderer', 'renderer', 'packages')
    (ws / 'robots' / 'notes').mkdir(parents=True)


SCRIPT = Path()


def run_case(scratch: Path, case) -> str:
    name, argv, environ, stdin, shown = case
    home = scratch / name / 'home'
    if home.parent.exists():
        shutil.rmtree(home.parent)
    instance(home)
    paths = world.build(home)
    env = {'HOME': str(home), 'PATH': '/usr/bin:/bin', 'TZ': 'UTC', 'COLUMNS': '100', 'LANG': 'C.UTF-8',
           'WS_TARGET': str(paths['root'])}
    env.update(environ)
    env = {k: v for k, v in env.items() if v != ''}
    import json
    result = subprocess.run([sys.executable, '-c', LAUNCH, str(SCRIPT), *argv],
                            env=env, cwd=paths['root'], capture_output=True, text=True,
                            input=json.dumps(stdin) if stdin is not None else '')
    files = {}
    for rel in shown:
        path = paths['root'] / rel
        files[rel] = world.normalize(path.read_text(), home) if path.exists() else None
    return world.report(result.returncode, world.normalize(result.stdout, home),
                        world.normalize(result.stderr, home), files)


def main() -> None:
    global SCRIPT
    SCRIPT = Path(sys.argv[1]).resolve()
    scratch = (Path(sys.argv[2]) if len(sys.argv) > 2 else Path(tempfile.mkdtemp())).resolve()
    out = HERE / 'recorded' / 'claude'
    out.mkdir(parents=True, exist_ok=True)
    for case in world.CASES:
        (out / f'{case[0]}.txt').write_text(run_case(scratch, case))
        print(case[0])


if __name__ == '__main__':
    main()
