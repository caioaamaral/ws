"""`ws status`, `ws activate` and `ws deactivate` through `ws.cli.main`, case by case (shell_world.CASES), against
what the bash commands printed (recorded/<command>/): the exit code, stdout, stderr and, for a shell `ws activate`
would start, its command line, start file and environment, and the saved environment. The exec is caught."""
import os
from pathlib import Path

import pytest

import shell_world as world
from conftest import TOOL
from ws import cli

RECORDED = Path(__file__).parent / 'recorded'


class Started(Exception):
    """The exec of the shell, caught: its command line, start file and environment."""

    def __init__(self, argv, rcfile, env):
        super().__init__(argv)
        self.argv, self.rcfile, self.env = argv, rcfile, env


@pytest.fixture
def run_case(tmp_path, monkeypatch, capfd):
    def run(case: world.Case) -> str:
        fakebin = tmp_path / 'fakebin'
        fakebin.mkdir()
        home, env, cwd = world.build(tmp_path, case, fakebin)
        for name in list(os.environ):
            monkeypatch.delenv(name)
        for name, value in env.items():
            monkeypatch.setenv(name, value)
        monkeypatch.chdir(cwd)

        def execvpe(file, argv, environ):
            raise Started(argv, Path(argv[2]).read_text(), dict(environ))
        monkeypatch.setattr(os, 'execvpe', execvpe)
        started = None
        try:
            code = cli.main(list(case.argv))
        except Started as caught:
            started, code = caught, 0
        out, err = capfd.readouterr()
        shown = {}
        if case.shell:
            shown = world.shell_parts(started and started.argv, started and started.rcfile, started and started.env,
                                      home, TOOL)
        return world.report(code, world.normalize(out, home, TOOL), world.normalize(err, home, TOOL), shown)
    return run


def cases(command):
    return [pytest.param(command, case, id=f'{command}-{case.name}') for case in world.CASES[command]]


def describe_the_recorded_cases():
    @pytest.mark.parametrize('command,case', cases('status') + cases('activate') + cases('deactivate'))
    def it_prints_what_the_bash_command_printed(run_case, command, case):
        assert run_case(case) == (RECORDED / command / f'{case.name}.txt').read_text()
