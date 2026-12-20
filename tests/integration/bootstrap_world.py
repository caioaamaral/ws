"""Made-up machines for `ws bootstrap`, and the cases recorded on them.

Every case starts from a fresh sandbox: a HOME (`<sandbox>/home`, WS_HOME its `ws/`), a PATH that mirrors /usr/bin and
/bin without the commands ws bootstrap looks for (gh, ruby, claude, uv, mdtrack, mdtrailer, mdquill), so the list of
what is missing does not depend on the machine, a fake uv (WS_UV) and a fake systemctl (WS_SYSTEMCTL) that record
their calls, and bare repositories for the URLs: no network, no real uv, no real systemd. `record_bootstrap.py` ran
each case with the bash `lib/ws/ws-bootstrap` of f8f917b and saved what it printed in `recorded/bootstrap/`;
`test_bootstrap_recorded.py` runs each with `ws.commands.bootstrap` and compares.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Callable

NOT_ON_PATH = {'gh', 'ruby', 'claude', 'uv', 'mdtrack', 'mdtrailer', 'mdquill'}

FAKE_UV = '#!/bin/sh\necho "$*" >>"{log}"\nfor c in ws claude-metrics; do ln -sfn "{tool}/bin/$c" "$UV_TOOL_BIN_DIR/$c"; done\n'
FAILING_UV = '#!/bin/sh\necho "$*" >>"{log}"\necho "error: no network" >&2\necho "  caused by: dns" >&2\nexit 1\n'
# active and enabled while <sandbox>/active exists
FAKE_SYSTEMCTL = ('#!/bin/sh\necho "$*" >>"{log}"\ncase "$*" in *is-active*|*is-enabled*) [ -e "{active}" ] || exit 3 ;; '
                  'esac\n')


def path_mirror(folder: Path) -> Path:
    """A folder of links to every command of /usr/bin and /bin but NOT_ON_PATH."""
    if folder.is_dir():
        return folder
    folder.mkdir(parents=True)
    for source in ('/usr/bin', '/bin'):
        for name in sorted(os.listdir(source)):
            if name in NOT_ON_PATH or (folder / name).exists():
                continue
            os.symlink(os.path.join(source, name), folder / name)
    return folder


def executable(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o755)
    return path


def git(*args: str, env: dict) -> None:
    subprocess.run(['git', *args], check=True, capture_output=True, env=env)


def workspace(root: Path, name: str, kind: str, group: str = '', extra: str = '') -> Path:
    (root / '.ws').mkdir(parents=True, exist_ok=True)
    group_line = f'\tgroup = {group}\n' if group else ''
    (root / '.ws' / 'config').write_text(f'[workspace]\n\tname = {name}\n\tkind = {kind}\n{group_line}{extra}')
    return root


def commit_and_bare(folder: Path, bare: Path, env: dict) -> str:
    """Commits everything in folder (a repository made here) and clones it bare at <bare>: the URL."""
    if not (folder / '.git').exists():
        git('init', '-q', str(folder), env=env)
    git('-C', str(folder), 'add', '-A', env=env)
    git('-C', str(folder), 'commit', '-qm', 'init', env=env)
    git('clone', '-q', '--bare', str(folder), str(bare), env=env)
    return str(bare)


class World:
    """One case's sandbox: sandbox, home, ws (WS_HOME), tool (the checkout), env (the environment of the run)."""

    def __init__(self, sandbox: Path, tool: Path, mirror: Path):
        self.sandbox, self.tool = sandbox, tool
        self.home = sandbox / 'home'
        self.ws = self.home / 'ws'
        self.remotes = sandbox / 'remotes'
        self.home.mkdir(parents=True)
        self.remotes.mkdir()
        gitconfig = sandbox / 'gitconfig'
        gitconfig.write_text('[user]\n\tname = ci\n\temail = ci@example.com\n[init]\n\tdefaultBranch = main\n')
        self.env = {'HOME': str(self.home), 'WS_MANAGED_SETTINGS': str(self.home / 'managed.json'),
                    'PATH': str(mirror), 'LANG': 'C.UTF-8', 'GIT_CONFIG_GLOBAL': str(gitconfig),
                    'GIT_CONFIG_NOSYSTEM': '1',
                    'WS_UV': str(executable(sandbox / 'fakes' / 'uv',
                                            FAKE_UV.format(log=sandbox / 'uv.log', tool=tool))),
                    'WS_SYSTEMCTL': str(executable(sandbox / 'fakes' / 'systemctl', FAKE_SYSTEMCTL.format(
                        log=sandbox / 'systemctl.log', active=sandbox / 'active')))}

    def instance(self, git_repo: bool = False) -> None:
        """The instance hub-1 holding robots-sim (autoproj, group robots) and renderer (packages, one package missing);
        it lists notes (a folder, not a workspace) and ghost (no url, not there); a [link] section for plans/."""
        workspace(self.ws, 'hub-1', 'instance', extra=(
            '[workspace "robots-sim"]\n\tpath = robots/robots-sim\n'
            '[workspace "renderer"]\n\tpath = renderer\n'
            '[workspace "notes"]\n\tpath = robots/notes\n'
            '[workspace "ghost"]\n\tpath = ghost\n'
            '[link "plans"]\n\tat = plans/<ws path>\n\tto = <ws path>/plans\n\teach = workspace\n'))
        workspace(self.ws / 'robots' / 'robots-sim', 'robots-sim', 'autoproj', 'robots')
        (self.ws / 'robots' / 'robots-sim' / 'plans').mkdir()
        workspace(self.ws / 'renderer', 'renderer', 'packages')
        (self.ws / 'renderer' / 'plans').mkdir()
        (self.ws / 'renderer' / '.ws' / 'manifest').write_text(
            '[package "shadows"]\n\tpath = src/shadows\n[package "lights"]\n\tpath = src/lights\n')
        (self.ws / 'renderer' / 'src' / 'lights').mkdir(parents=True)
        (self.ws / 'robots' / 'notes').mkdir(parents=True)
        if git_repo:
            (self.ws / 'plans').mkdir(exist_ok=True)
            (self.ws / 'todo.trailer.md').write_text('# todo\n')
            git('init', '-q', str(self.ws), env=self.env)

    def settings(self, path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def installed(self) -> None:
        """What an earlier ws bootstrap left: the links uv makes, the others, the templates."""
        bin_dir = self.home / '.local' / 'bin'
        bin_dir.mkdir(parents=True)
        for name in ('ws', 'claude-metrics'):
            os.symlink(self.tool / 'bin' / name, bin_dir / name)
        for name, target in (('lint-markdown', 'scripts/linters/markdown.py'), ('lint-mermaid', 'scripts/linters/mermaid.sh'),
                             ('render-mermaid', 'scripts/render/mermaid.sh')):
            os.symlink(self.tool / target, bin_dir / name)
        completions = self.home / '.local' / 'share' / 'bash-completion' / 'completions'
        completions.mkdir(parents=True)
        for name in ('ws', 'wcd'):
            os.symlink(self.tool / 'lib' / 'ws' / 'completion.bash', completions / name)
        shutil.copytree(self.tool / 'templates', self.home / '.local' / 'share' / 'ws' / 'templates', symlinks=True)

    def global_config(self, text: str) -> None:
        path = self.home / '.config' / 'ws' / 'config'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


# --- the cases: (name, argv, setup, files shown) ----------------------------------------------------------------------

def nothing(world: World) -> None:
    pass


def machine_again(world: World) -> None:
    world.installed()
    world.env['PATH'] += f':{world.home}/.local/bin'


def machine_no_uv(world: World) -> None:
    world.env['WS_UV'] = str(world.sandbox / 'fakes' / 'none')


def machine_uv_fails(world: World) -> None:
    world.installed()
    executable(Path(world.env['WS_UV']), FAILING_UV.format(log=world.sandbox / 'uv.log'))


def machine_in_the_way(world: World) -> None:
    """A file where a link goes, a link elsewhere, stale templates, ~/ws/templates a link into the package, and
    XDG_BIN_HOME and BASH_COMPLETION_USER_DIR set."""
    world.env['XDG_BIN_HOME'] = str(world.home / 'bin')
    world.env['BASH_COMPLETION_USER_DIR'] = str(world.home / 'completion')
    (world.home / 'bin').mkdir()
    (world.home / 'bin' / 'lint-markdown').write_text('#!/bin/sh\n')
    os.symlink('/nowhere', world.home / 'bin' / 'lint-mermaid')
    templates = world.home / '.local' / 'share' / 'ws' / 'templates'
    (templates / 'old').mkdir(parents=True)
    world.ws.mkdir()
    os.symlink(world.tool / 'templates', world.ws / 'templates')


def instance_first(world: World) -> None:
    """The instance, a git repository holding a trackable file; telemetry never set up; a workspace's settings with
    the rules to add and the variables an older ws wrote."""
    world.instance(git_repo=True)
    world.settings(world.ws / 'renderer' / '.claude' / 'settings.json',
                   '{"permissions": {"allow": ["Bash(make:*)"]}, "env": {"CLAUDE_CODE_ENABLE_TELEMETRY": "1",\n'
                   '  "OTEL_LOGS_EXPORTER": "otlp", "OTEL_EXPORTER_OTLP_ENDPOINT": "http://h:1"}}\n')
    world.settings(world.ws / 'robots' / 'robots-sim' / '.claude' / 'settings.json', '[1, 2]\n')


def telemetry(state: str | None, active: bool = False, claude: str | None = None) -> Callable[[World], None]:
    def setup(world: World) -> None:
        world.instance()
        world.installed()
        if state is not None:
            world.global_config(f'[metrics]\n\ttelemetry = {state}\n')
        if active:
            (world.sandbox / 'active').touch()
        if claude is not None:
            world.settings(world.home / '.claude' / 'settings.json', claude)
    return setup


def housekeeping_fails(world: World) -> None:
    world.instance()
    world.installed()
    world.global_config('[metrics]\n\ttelemetry = false\n')
    (world.ws / 'renderer' / 'README.md').write_text('[gone](gone.md) and [also](also.md)\n')


def remote_workspace(world: World) -> str:
    """A bare buildconf (branch stable) and a bare autoproj workspace sim of group grp wrapping it: the URL."""
    conf = world.sandbox / 'build' / 'conf'
    conf.mkdir(parents=True)
    (conf / 'manifest').write_text('manifest\n')
    git('init', '-q', str(conf), env=world.env)
    git('-C', str(conf), 'checkout', '-qb', 'stable', env=world.env)
    conf_url = commit_and_bare(conf, world.remotes / 'conf.git', world.env)
    sim = workspace(world.sandbox / 'build' / 'sim', 'sim', 'autoproj', 'grp',
                    extra=f'[source]\n\turl = {conf_url}\n\tbranch = stable\n\tpath = autoproj\n')
    return commit_and_bare(sim, world.remotes / 'ws-sim.git', world.env)


def url_workspace(world: World) -> list[str]:
    world.installed()
    world.global_config('[metrics]\n\ttelemetry = false\n')
    return [remote_workspace(world)]


def url_path(world: World) -> list[str]:
    url = url_workspace(world)[0]
    (world.sandbox / 'there').mkdir()
    return [url, str(world.sandbox / 'there' / 'sim')]


def url_path_not_empty(world: World) -> list[str]:
    url = url_workspace(world)[0]
    (world.sandbox / 'there').mkdir()
    (world.sandbox / 'there' / 'file').touch()
    return [url, str(world.sandbox / 'there')]


def url_empty_target(world: World) -> list[str]:
    url = url_workspace(world)[0]
    (world.ws / 'grp' / 'sim').mkdir(parents=True)
    return [url]


def url_exists_already(world: World) -> list[str]:
    url = url_workspace(world)[0]
    (world.ws / 'grp' / 'sim').mkdir(parents=True)
    (world.ws / 'grp' / 'sim' / 'file').touch()
    return [url]


def url_no_workspace(world: World) -> list[str]:
    url_workspace(world)
    return [str(world.remotes / 'conf.git')]


def url_clone_fails(world: World) -> list[str]:
    url_workspace(world)
    return [str(world.remotes / 'missing.git')]


def url_instance(world: World, clash: bool = False) -> list[str]:
    """An instance listing sim (with its URL) and pk (no URL), cloned into a ~/ws that holds a file already: another
    than the instance's, or with clash, its README.md (which mv -n refuses to replace)."""
    world.installed()
    world.global_config('[metrics]\n\ttelemetry = false\n')
    sim_url = remote_workspace(world)
    hub = workspace(world.sandbox / 'build' / 'hub', 'hub-9', 'instance', extra=(
        f'[workspace "sim"]\n\tpath = grp/sim\n\turl = {sim_url}\n[workspace "pk"]\n\tpath = pk\n'))
    (hub / 'README.md').write_text('hub\n')
    url = commit_and_bare(hub, world.remotes / 'ws-hub-9.git', world.env)
    world.ws.mkdir()
    (world.ws / ('README.md' if clash else 'mine.md')).write_text('mine\n')
    return [url]


def url_instance_clash(world: World) -> list[str]:
    return url_instance(world, clash=True)


def active(world: World) -> None:
    telemetry('true')(world)
    world.env['WS_ACTIVE'] = str(world.ws / 'renderer')


Setup = Callable[[World], 'list[str] | None']
FILES = ('~/.claude/settings.json', '<sandbox>/systemctl.log', '<sandbox>/uv.log', '~/.config/ws/config')

CASES: list[tuple[str, list[str], Setup, tuple[str, ...]]] = [
    ('help', ['bootstrap', '--help'], nothing, ()),
    ('bad-option', ['bootstrap', '-x'], nothing, ()),
    ('too-many', ['bootstrap', 'a', 'b', 'c'], nothing, ()),
    ('machine', ['bootstrap'], nothing, FILES),
    ('machine-again', ['bootstrap'], machine_again, FILES),
    ('machine-no-uv', ['bootstrap'], machine_no_uv, FILES),
    ('machine-uv-fails', ['bootstrap'], machine_uv_fails, FILES),
    ('machine-in-the-way', ['bootstrap'], machine_in_the_way, FILES),
    ('instance', ['-C', 'hub-1', 'bootstrap'], instance_first,
     (*FILES, '~/ws/renderer/.claude/settings.json', '~/ws/robots/robots-sim/.claude/settings.json',
      '~/ws/robots/robots-sim/packages/COLCON_IGNORE')),
    ('telemetry-false-running', ['-C', 'renderer', 'bootstrap'], telemetry('no', active=True), FILES),
    ('telemetry-on-stopped', ['-C', 'renderer', 'bootstrap'], telemetry('true'), FILES),
    ('telemetry-on-running', ['-C', 'renderer', 'bootstrap'], telemetry('yes', active=True), FILES),
    ('telemetry-claude-off', ['-C', 'renderer', 'bootstrap'],
     telemetry(None, claude='{"env": {"CLAUDE_CODE_ENABLE_TELEMETRY": "0"}}\n'), FILES),
    ('telemetry-bad-settings', ['-C', 'renderer', 'bootstrap'], telemetry(None, claude='{"env": null}\n'), FILES),
    ('active', ['bootstrap'], active, FILES),
    ('housekeeping-fails', ['-C', 'renderer', 'bootstrap'], housekeeping_fails, ()),
    ('url-workspace', ['bootstrap'], url_workspace, ('~/ws/grp/sim/autoproj/manifest',)),
    ('url-path', ['bootstrap'], url_path, ('<sandbox>/there/sim/.ws/config', '<sandbox>/there/sim/sim/.ws/config')),
    ('url-path-not-empty', ['bootstrap'], url_path_not_empty, ()),
    ('url-empty-target', ['bootstrap'], url_empty_target, ('~/ws/grp/sim/.ws/config',)),
    ('url-exists-already', ['bootstrap'], url_exists_already, ()),
    ('url-no-workspace', ['bootstrap'], url_no_workspace, ()),
    ('url-clone-fails', ['bootstrap'], url_clone_fails, ()),
    ('url-instance', ['bootstrap'], url_instance, ('~/ws/README.md', '~/ws/mine.md', '~/ws/grp/sim/autoproj/manifest')),
    ('url-instance-clash', ['bootstrap'], url_instance_clash, ('~/ws/README.md', '~/ws/grp/sim/.ws/config')),
]


def prepare(sandbox: Path, tool: Path, mirror: Path, case) -> tuple[World, list[str]]:
    """The case's world, and the full argv (a URL setup returns the arguments that follow `bootstrap`)."""
    name, argv, setup, _ = case
    world = World(sandbox, tool, mirror)
    extra = setup(world) or []
    return world, [*argv, *extra]


def resolve(world: World, shown: str) -> Path:
    return Path(shown.replace('<sandbox>', str(world.sandbox)).replace('~', str(world.home), 1))


def tree(world: World) -> str:
    """The links and folders the machine part makes, and the staging folders left in ~/ws."""
    lines = []
    for top in (world.home / '.local' / 'bin', world.home / 'bin',
                world.home / '.local' / 'share' / 'bash-completion' / 'completions', world.home / 'completion'):
        if top.is_dir():
            for name in sorted(os.listdir(top)):
                path = top / name
                kind = 'folder' if path.is_dir() else 'file'
                lines.append(f'{path} -> {os.readlink(path)}' if path.is_symlink() else f'{path} ({kind})')
    templates = world.home / '.local' / 'share' / 'ws' / 'templates'
    if templates.is_dir():
        lines.append(f'{templates}: {" ".join(sorted(os.listdir(templates)))}')
    if world.ws.is_dir():
        lines += [f'staging left: {name}' for name in sorted(os.listdir(world.ws)) if name.startswith('.bootstrap.')]
    return ''.join(line + '\n' for line in lines)


STAGING = re.compile(r'(\.bootstrap\.)[A-Za-z0-9_]+')
INSTALL_LINE = re.compile(r'^(  install \S+ \()([^)]*)\)$', re.M)


def normalize(text: str, world: World) -> str:
    """The checkout, the sandbox and the home as names; the templates' folders, which find lists in the order the
    file system gives, sorted; the staging folder's random part."""
    text = text.replace(str(world.tool), '<tool>').replace(str(world.home), '<home>')
    text = STAGING.sub(r'\1XXXXXX', text.replace(str(world.sandbox), '<sandbox>'))
    return INSTALL_LINE.sub(lambda m: m.group(1) + ' '.join(sorted(m.group(2).split())) + ')', text)


def report(world: World, code: int, out: str, err: str, shown: tuple[str, ...]) -> str:
    parts = [f'exit {code}\n', '--- stdout\n', out, '--- stderr\n', err, '--- tree\n', tree(world)]
    for rel in shown:
        path = resolve(world, rel)
        parts += [f'--- file {rel}\n', path.read_text() if path.is_file() else 'none\n']
    return normalize(''.join(parts), world)
