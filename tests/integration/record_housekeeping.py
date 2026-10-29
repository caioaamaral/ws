"""Records what `ws housekeeping` printed before the port, case by case (housekeeping_world.CASES), into
recorded/housekeeping/.

Run once, on a checkout from before the port (f8f917b: `git worktree add <checkout> f8f917b`), whose bin/ws still runs
lib/ws/ws-housekeeping: python3 tests/integration/record_housekeeping.py <checkout> [<scratch>]. Each case runs in a
fresh world under <scratch> (default: a temporary folder, not under a workspace).
"""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import housekeeping_world as world  # noqa: E402


def run_case(tool: Path, scratch: Path, case) -> str:
    name, argv, setup, shown = case
    home = scratch / name / 'home'
    if home.parent.exists():
        shutil.rmtree(home.parent)
    world.make_instance(home)
    paths = world.build(home)
    env = {'HOME': str(home), 'PATH': '/usr/bin:/bin', 'TZ': 'UTC', 'LANG': 'C.UTF-8'}
    env.update(setup(home, paths))
    result = subprocess.run([str(tool / 'bin' / 'ws'), *argv], env=env, cwd='/', capture_output=True, text=True)
    return world.report(result.returncode, world.normalize(result.stdout, home), world.normalize(result.stderr, home),
                        world.files(paths['ws'], shown, home), world.links(paths['ws']))


def main() -> None:
    tool = Path(sys.argv[1]).resolve()
    scratch = (Path(sys.argv[2]) if len(sys.argv) > 2 else Path(tempfile.mkdtemp())).resolve()
    out = HERE / 'recorded' / 'housekeeping'
    out.mkdir(parents=True, exist_ok=True)
    for case in world.CASES:
        (out / f'{case[0]}.txt').write_text(run_case(tool, scratch, case))
        print(case[0])


if __name__ == '__main__':
    main()
