"""Records what `ws bootstrap` printed before the port, case by case (bootstrap_world.CASES), into recorded/bootstrap/.

Run once, on a checkout where `ws bootstrap` is still the bash lib/ws/ws-bootstrap (f8f917b):
python3 tests/integration/record_bootstrap.py <checkout> [<scratch>]. Each case runs `<checkout>/bin/ws` in a fresh
sandbox under <scratch> (default: a temporary folder).
"""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE)]

import bootstrap_world as world  # noqa: E402


def main() -> None:
    tool = Path(sys.argv[1]).resolve()
    scratch = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(tempfile.mkdtemp())
    mirror = world.path_mirror(scratch / 'path')
    out_dir = HERE / 'recorded' / 'bootstrap'
    out_dir.mkdir(parents=True, exist_ok=True)
    for case in world.CASES:
        sandbox = scratch / case[0]
        if sandbox.exists():
            shutil.rmtree(sandbox)
        sandbox.mkdir(parents=True)
        made, argv = world.prepare(sandbox, tool, mirror, case)
        result = subprocess.run([str(tool / 'bin' / 'ws'), *argv], env=made.env, cwd=sandbox, capture_output=True,
                                text=True, stdin=subprocess.DEVNULL)
        text = world.report(made, result.returncode, result.stdout, result.stderr, case[3])
        (out_dir / f'{case[0]}.txt').write_text(text)
        print(case[0], result.returncode)


if __name__ == '__main__':
    main()
