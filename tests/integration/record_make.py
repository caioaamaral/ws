"""Records what `ws manifest`, `ws package` and `ws workspace` printed before the port, case by case
(make_world.CASES), into recorded/make/.

Run once, on the scripts as they were before the port (lib/ws/ws-manifest, ws-package and ws-workspace of f8f917b,
still in the checkout): python3 tests/integration/record_make.py [<scratch>]. Each case runs `bin/ws` in a fresh
world under <scratch> (default: a temporary folder; never under ~/ws).
"""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent), str(HERE.parent.parent / 'lib')]

import make_world as world  # noqa: E402

WS = HERE.parent.parent / 'bin' / 'ws'


def run_case(scratch: Path, case) -> str:
    name, argv, _, setup, shown = case
    home = scratch / name / 'home'
    if home.parent.exists():
        shutil.rmtree(home.parent)
    home.mkdir(parents=True)
    env = world.build(home)
    setup(home)
    env.update(world.environ(case, home))
    result = subprocess.run([sys.executable, str(WS), *argv], env=env, cwd=home, capture_output=True, text=True,
                            stdin=subprocess.DEVNULL)
    return world.report(result.returncode, result.stdout, world.strip_script_lines(result.stderr), home, shown)


def main() -> None:
    scratch = (Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp())).resolve()
    out = HERE / 'recorded' / 'make'
    out.mkdir(parents=True, exist_ok=True)
    for case in world.CASES:
        (out / f'{case[0]}.txt').write_text(run_case(scratch, case))
        print(case[0])


if __name__ == '__main__':
    main()
