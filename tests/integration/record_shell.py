"""Records what `ws status`, `ws activate` and `ws deactivate` printed before their port (shell_world.CASES) into
recorded/<command>/.

Run once, with a checkout whose commands are still the bash scripts (f8f917b): python3
tests/integration/record_shell.py <checkout> [<scratch>]. Each case runs `<checkout>/bin/ws` in a fresh world under
<scratch> (default: a temporary folder), with a fake `bash` first on PATH: it runs scripts with the real bash, and
for the shell `ws activate` starts (`bash --rcfile <file> -i`) it keeps the start file and the environment instead.
"""
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent), str(HERE.parent.parent / 'lib')]

import shell_world as world  # noqa: E402

FAKE_BASH = '''#!/usr/bin/python3
import json, os, sys
if '--rcfile' in sys.argv:
    rc = sys.argv[sys.argv.index('--rcfile') + 1]
    with open({captured!r}, 'w') as out:
        json.dump({{'argv': sys.argv, 'rcfile': open(rc).read(), 'env': dict(os.environ)}}, out)
    sys.exit(0)
os.execv('/bin/bash', ['bash', *sys.argv[1:]])
'''


def run_case(scratch: Path, tool: Path, command: str, case: world.Case) -> str:
    folder = scratch / command / case.name
    if folder.exists():
        shutil.rmtree(folder)
    fakebin = folder / 'fakebin'
    fakebin.mkdir(parents=True)
    captured = folder / 'captured.json'
    (fakebin / 'bash').write_text(FAKE_BASH.format(captured=str(captured)))
    (fakebin / 'bash').chmod(0o755)
    home, env, cwd = world.build(folder, case, fakebin)
    result = subprocess.run([str(tool / 'bin' / 'ws'), *case.argv], env=env, cwd=cwd, capture_output=True,
                            text=True, stdin=subprocess.DEVNULL)
    shown = {}
    if case.shell:
        shell = json.loads(captured.read_text()) if captured.exists() else None
        shown = world.shell_parts(shell and shell['argv'], shell and shell['rcfile'], shell and shell['env'], home,
                                  tool)
    return world.report(result.returncode, world.normalize(result.stdout, home, tool),
                        world.normalize(result.stderr, home, tool), shown)


def main() -> None:
    tool = Path(sys.argv[1]).resolve()
    scratch = (Path(sys.argv[2]) if len(sys.argv) > 2 else Path(tempfile.mkdtemp())).resolve()
    for command, cases in world.CASES.items():
        out = HERE / 'recorded' / command
        out.mkdir(parents=True, exist_ok=True)
        for case in cases:
            (out / f'{case.name}.txt').write_text(run_case(scratch, tool, command, case))
            print(f'{command}/{case.name}')


if __name__ == '__main__':
    main()
