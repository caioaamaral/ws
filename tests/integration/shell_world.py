"""The cases of `ws status`, `ws activate` and `ws deactivate` recorded before their port, shared by the recorder
(`record_shell.py`) and the specs (`test_shell_recorded.py`).

Each case builds its world on the made-up instance of `tests/conftest.py` (`build`), runs `ws <argv>` in a folder
of it with a fixed environment, and is recorded as its exit code, stdout, stderr and, for `ws activate`, what the
shell it starts would get: its start file (`rcfile`), its environment and the saved environment (`base-env`). The
shell itself is not run: a fake `bash` (the recorder) or a fake exec (the specs) catches its command line.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Callable, NamedTuple

GIT_ENV = {
    'GIT_CONFIG_GLOBAL': '/dev/null', 'GIT_CONFIG_NOSYSTEM': '1',
    'GIT_AUTHOR_NAME': 'ci', 'GIT_AUTHOR_EMAIL': 'ci@example.com', 'GIT_AUTHOR_DATE': '2026-10-01T00:00:00Z',
    'GIT_COMMITTER_NAME': 'ci', 'GIT_COMMITTER_EMAIL': 'ci@example.com', 'GIT_COMMITTER_DATE': '2026-10-01T00:00:00Z',
}

# Variables the shell sets for itself, left out of the environments shown.
SHELL_OWN = ('PWD', 'OLDPWD', '_', 'PYTEST_CURRENT_TEST')


def environment(home: Path, fakebin: Path | None = None) -> dict[str, str]:
    """The environment every case starts from."""
    path = '/usr/bin:/bin' if fakebin is None else f'{fakebin}:/usr/bin:/bin'
    return {'HOME': str(home), 'PATH': path, 'LANG': 'C.UTF-8', 'XDG_RUNTIME_DIR': str(home / 'run'),
            'SHLVL': '3', **GIT_ENV}


def git(folder: Path, *args: str) -> None:
    subprocess.run(['git', '-C', str(folder), *args], check=True, capture_output=True,
                   env={'PATH': '/usr/bin:/bin', 'HOME': str(folder), **GIT_ENV})


def repo(folder: Path, commit: bool = True) -> None:
    git(folder, 'init', '-q', '-b', 'main')
    if commit:
        git(folder, 'add', '-A')
        git(folder, 'commit', '-qm', 'init')


def pushed(home: Path, folder: Path) -> None:
    """A repository with a commit, pushed to its remote origin (a bare repository under home/remotes)."""
    repo(folder)
    remote = home / 'remotes' / f'{folder.name}.git'
    remote.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(['git', 'init', '-q', '--bare', str(remote)], check=True, capture_output=True)
    git(folder, 'remote', 'add', 'origin', str(remote))
    git(folder, 'push', '-q', '-u', 'origin', 'main')


def renderer(home: Path) -> Path:
    return home / 'ws' / 'renderer'


# --- ws status ------------------------------------------------------------------------------------------------------

def _changes(home: Path) -> None:
    folder = renderer(home)
    (folder / 'a.txt').write_text('a\n')
    (folder / 'b.txt').write_text('b\n')
    pushed(home, folder)
    (folder / 'a.txt').write_text('changed\n')
    (folder / 'staged.txt').write_text('s\n')
    git(folder, 'add', 'staged.txt')
    (folder / 'new.txt').write_text('n\n')
    (folder / 'dir').mkdir()
    (folder / 'dir' / 'c.txt').write_text('c\n')
    (folder / 'with space.txt').write_text('w\n')


def _many(home: Path) -> None:
    folder = renderer(home)
    repo(folder)
    for i in range(45):
        (folder / f'f{i:02}.txt').write_text(f'{i}\n')


def _no_upstream(home: Path) -> None:
    folder = renderer(home)
    pushed(home, folder)
    git(folder, 'branch', '--unset-upstream')


def _not_pushed(home: Path) -> None:
    folder = renderer(home)
    pushed(home, folder)
    git(folder, 'commit', '-q', '--allow-empty', '-m', 'one')
    git(folder, 'commit', '-q', '--allow-empty', '-m', 'two')
    (folder / '.ws' / 'config').write_text((folder / '.ws' / 'config').read_text() + '\tisolated = false\n')


def _detached(home: Path) -> None:
    folder = renderer(home)
    pushed(home, folder)
    git(folder, 'checkout', '-q', '--detach')


def _instance(home: Path) -> None:
    from conftest import make_workspace
    ws = home / 'ws'
    with open(ws / '.ws' / 'config', 'a', encoding='utf-8') as config:
        config.write('[workspace "gone"]\n\tpath = gone\n')
    (ws / '.gitignore').write_text('robots/\nrenderer/\nscratch/\nmy-long-workspace-name/\n')
    repo(ws)
    repo(ws / 'robots' / 'robots-sim')
    make_workspace(ws / 'scratch', 'scratch', 'packages')
    repo(ws / 'scratch', commit=False)
    make_workspace(ws / 'my-long-workspace-name', 'my-long-workspace-name', 'packages')
    pushed(home, ws / 'my-long-workspace-name')


# --- ws activate ----------------------------------------------------------------------------------------------------

def _env_sh(home: Path) -> None:
    (home / 'ws' / 'robots' / 'robots-sim' / 'env.sh').write_text('export ROBOTS=1\n')


def _subfolder(home: Path) -> None:
    (renderer(home) / 'src' / 'deep').mkdir(parents=True)


def _spaced(home: Path) -> None:
    from conftest import write_config
    write_config(home / 'ws' / "my space's" / '.ws' / 'config', '[workspace]\n\tkind = packages\n')
    (home / 'ws' / "my space's" / 'env.sh').write_text(':\n')


def base_env_file(home: Path, fakebin: Path) -> Path:
    """The environment a first `ws activate` saved, as the bash wrote it: NAME=value entries ending with NUL."""
    saved = {'HOME': str(home), 'PATH': f'{fakebin}:/usr/bin:/bin', 'LANG': 'C.UTF-8',
             'XDG_RUNTIME_DIR': str(home / 'run'), 'WS_HOME': str(home / 'ws'), 'WS_TOOL': '/old/tool',
             'SAVED': 'yes', 'MULTI': 'one\ntwo', **GIT_ENV}
    path = home / 'run' / 'ws-base-env.saved'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b''.join(f'{key}={value}'.encode() + b'\0' for key, value in saved.items()))
    path.chmod(0o600)
    return path


class Case(NamedTuple):
    name: str  # recorded/<command>/<name>.txt
    argv: list[str]
    setup: Callable[[Path], None] | None = None
    environ: Callable[[Path, Path], dict[str, str]] | None = None  # (home, fakebin) -> variables added
    cwd: str = '.'  # relative to home
    shell: bool = False  # the case starts a shell: show its rcfile, environment and saved environment


def _active(home: Path, fakebin: Path) -> dict[str, str]:
    return {'WS_ACTIVE': str(renderer(home))}


def _activated(home: Path, fakebin: Path) -> dict[str, str]:
    """A shell an earlier `ws activate renderer` opened: its workspace's variables, and things its env.sh added."""
    root = str(renderer(home))
    return {'WS_ACTIVE': root, 'WS_ROOT': root, 'WS_NAME': 'renderer', 'WS_BASE_ENV': str(base_env_file(home, fakebin)),
            'PATH': f'/leaked/bin:{fakebin}:/usr/bin:/bin', 'LEAKED': 'yes', 'AUTOPROJ_CURRENT_ROOT': root,
            'WS_TARGET': root, 'WS_SHELL_ROOT': root}


def _restored(home: Path, fakebin: Path) -> dict[str, str]:
    return {**_activated(home, fakebin), 'WS_BASE_RESTORED': '1'}


def _missing_base(home: Path, fakebin: Path) -> dict[str, str]:
    return {**_activated(home, fakebin), 'WS_BASE_ENV': str(home / 'run' / 'ws-base-env.gone')}


STATUS = [
    Case('help', ['status', '--help']),
    Case('unknown-argument', ['status', '--frob', '--help']),
    Case('no-workspace', ['status']),
    Case('not-a-repository', ['-C', 'renderer', 'status']),
    Case('no-commit', ['-C', 'renderer', 'status'], lambda home: repo(renderer(home), commit=False)),
    Case('no-remote', ['-C', 'renderer', 'status'], lambda home: repo(renderer(home))),
    Case('clean', ['-C', 'renderer', 'status'], lambda home: pushed(home, renderer(home))),
    Case('clean-active', ['status'], lambda home: pushed(home, renderer(home)), _active),
    Case('changes', ['-C', 'renderer', 'status'], _changes),
    Case('changes-short', ['-C', 'renderer', 'status', '--short'], _changes),
    Case('many-changes', ['-C', 'renderer', 'status'], _many),
    Case('no-upstream', ['-C', 'renderer', 'status'], _no_upstream),
    Case('not-pushed', ['-C', 'renderer', 'status'], _not_pushed),
    Case('detached', ['-C', 'renderer', 'status'], _detached),
    Case('instance', ['-C', 'hub-1', 'status'], _instance),
    Case('instance-short', ['-C', 'hub-1', 'status', '--short'], _instance),
]

ACTIVATE = [
    Case('help', ['activate', '--help']),
    Case('print-wcd', ['activate', '--print-wcd']),
    Case('print-wcd-after-others', ['activate', 'renderer', '--print-wcd']),
    Case('no-workspace-named', ['activate']),
    Case('no-workspace-named-root', ['activate', '--root', '--dry-run']),
    Case('unknown-option', ['activate', '--frob', 'renderer']),
    Case('two-workspaces', ['activate', 'renderer', 'robots-sim']),
    Case('unknown-workspace', ['activate', 'nope']),
    Case('path-not-held', ['activate', '.']),
    Case('path-missing', ['activate', './nowhere']),
    Case('env-sh-missing', ['activate', 'robots-sim']),
    Case('env-sh-missing-dry-run', ['activate', '--dry-run', 'robots-sim']),
    Case('dry-run', ['activate', '--dry-run', 'renderer']),
    Case('dry-run-root', ['activate', '--root', '--dry-run', 'renderer']),
    Case('dry-run-path', ['activate', '--dry-run', '.'], _subfolder, cwd='ws/renderer/src/deep'),
    Case('dry-run-tilde', ['activate', '--dry-run', '~/ws/renderer/src'], _subfolder),
    Case('dry-run-relative-name', ['activate', '--dry-run', 'robots/robots-sim'], _env_sh, cwd='ws'),
    Case('dry-run-in-activated-shell', ['activate', '--dry-run', 'renderer'], None, _activated),
    Case('shell', ['activate', 'renderer'], shell=True),
    Case('shell-root', ['activate', '--root', 'renderer'], shell=True),
    Case('shell-env-sh', ['activate', 'robots-sim'], _env_sh, shell=True),
    Case('shell-quoted', ['activate', "ws/my space's"], _spaced, shell=True),
    Case('shell-target', ['-C', 'robots-sim', 'activate', 'renderer'], shell=True),
    Case('shell-from-activated', ['activate', 'robots-sim'], _env_sh, _activated, shell=True),
    Case('shell-restored-already', ['activate', 'robots-sim'], _env_sh, _restored, shell=True),
    Case('shell-base-env-gone', ['activate', 'renderer'], None, _missing_base, shell=True),
]

DEACTIVATE = [
    Case('help', ['deactivate', '-h', 'x']),
    Case('outside', ['deactivate']),
    Case('inside', ['deactivate'], None, _active),
]

CASES = {'status': STATUS, 'activate': ACTIVATE, 'deactivate': DEACTIVATE}


def build(scratch: Path, case: Case, fakebin: Path) -> tuple[Path, dict[str, str], Path]:
    """The case's world under scratch: (home, environment, the folder to run in)."""
    from conftest import make_workspace
    home = scratch / 'home'
    ws = home / 'ws'
    make_workspace(ws, 'hub-1', 'instance', extra='[workspace "robots-sim"]\n\tpath = robots/robots-sim\n'
                                                 '[workspace "renderer"]\n\tpath = renderer\n')
    make_workspace(ws / 'robots' / 'robots-sim', 'robots-sim', 'autoproj', 'robots')
    make_workspace(ws / 'renderer', 'renderer', 'packages')
    (ws / 'robots' / 'notes').mkdir(parents=True)
    (home / 'run').mkdir()
    if case.setup:
        case.setup(home)
    env = environment(home, fakebin)
    if case.environ:
        env.update(case.environ(home, fakebin))
    return home, env, home / case.cwd


def normalize(text: str, home: Path, tool: Path) -> str:
    text = text.replace(str(tool), '<tool>').replace(str(home), '<home>')
    text = re.sub(r'[^\s:=]*/fakebin\b', '<fakebin>', text)
    text = re.sub(r'ws-activate\.[A-Za-z0-9]{6}', 'ws-activate.<random>', text)
    return re.sub(r'ws-base-env\.[A-Za-z0-9]{6}', 'ws-base-env.<random>', text)


def shown_environment(entries: list[str], home: Path, tool: Path) -> str:
    """Sorted NAME=value entries, without what the shell sets for itself, one per line (newlines shown as \\n)."""
    kept = sorted(entry for entry in entries if entry.split('=', 1)[0] not in SHELL_OWN)
    return ''.join(normalize(entry.replace('\n', '\\n'), home, tool) + '\n' for entry in kept)


def base_env(home: Path, tool: Path) -> str:
    """The saved environments under home/run, by name (a made one's random part shown as <random>, so the order does not
    hang on it), with their entries."""
    parts = []
    for path in sorted((home / 'run').glob('ws-base-env.*'), key=lambda path: normalize(path.name, home, tool)):
        entries = [entry.decode() for entry in path.read_bytes().split(b'\0') if entry]
        parts.append(f'{normalize(path.name, home, tool)} (mode {path.stat().st_mode & 0o777:o})\n'
                     + shown_environment(entries, home, tool))
    return ''.join(parts) or 'none\n'


def report(code: int, out: str, err: str, shown: dict[str, str]) -> str:
    parts = [f'exit {code}\n', '--- stdout\n', out, '--- stderr\n', err]
    for name, text in shown.items():
        parts += [f'--- {name}\n', text]
    return ''.join(parts)


def shell_parts(argv: list[str] | None, rcfile: str | None, env: dict[str, str] | None, home: Path,
                tool: Path) -> dict[str, str]:
    """What the shell would have started with: its command line, start file, environment, the saved environment."""
    if argv is None:
        return {'shell': 'none\n', 'base-env': base_env(home, tool)}
    return {'shell': normalize(' '.join(['bash', *argv[1:]]), home, tool) + '\n',
            'rcfile': normalize(rcfile or '', home, tool),
            'environment': shown_environment([f'{k}={v}' for k, v in (env or {}).items()], home, tool),
            'base-env': base_env(home, tool)}

