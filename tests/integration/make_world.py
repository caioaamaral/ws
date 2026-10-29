"""A made-up world for the commands that make things (`ws manifest`, `ws package`, `ws workspace`), and the cases
recorded on it: the instance of tests/conftest.py, made-up templates in the data folder (WS_DATA) that hit every
rule of copy_template (a file for some kinds only, `.template`, `{{name}}` in a name, kind blocks, an executable, a
file without a last newline, folders that sort around their files), and packages under the workspaces' src/.

`record_make.py` ran each case with the bash scripts of f8f917b (`lib/ws/ws-manifest`, `ws-package`,
`ws-workspace`), before the port, and saved the result in `recorded/make/`; `test_make_recorded.py` runs each with
the port and compares. Every case starts from a fresh world, in the folder `<home>`, with LANG=C.UTF-8 (the order the
bash's `sort` gave depends on the locale), a fake `claude` on PATH that logs its arguments, and git's global and
system config out of the way.
"""
from __future__ import annotations

import datetime
import os
import re
import stat
from pathlib import Path
from typing import Callable

TEMPLATES = {
    'package/README.md': '# {{name}}\n\n{{description}}\n\nA {{kind}} package, {{date}}.\n',
    'package/CHANGELOG.rst': 'Changelog\n=========\n\n0.1.0 ({{date}})\n',
    'package/.gitignore.template': '/build/\n',
    'package/docs/adr/README.md': '# The ADRs of {{name}}\n',
    'package/docs-extra/notes.md': 'notes\n',
    'package/Upper.md': 'upper\n',
    'package/bin/run.sh': '#!/bin/sh\necho {{name}}\n',
    'package/{{name}}.txt': '{{name}} {{name}}\n',
    'package/NOTES@autoproj,unreal-dev': 'colcon\n',
    'package/blocks.md': ('all\n{{#packages}}\npackages only\n{{/packages}}\n{{#autoproj,unreal-dev}}\nbuilt\n'
                          '{{/autoproj,unreal-dev}}\nend\n'),
    'package/noeol.txt': 'no last newline {{name}}',
    'package/ros/COLCON_IGNORE@autoproj': '',
    'package-ros/package.xml': '<package><name>{{name}}</name><description>{{description}}</description></package>\n',
    'package-ros/README.md': '# {{name}} ({{kind}})\n',
    'package-bare/README.md': '# {{name}}\n',
    'workspace/README.md': ('# {{name}}\n\nname {{name}}, group {{group}}{{of_group}}, kind {{kind}}\npath {{path}}\n'
                            'buildconf {{buildconf}} ({{branch}}) in {{buildconf_dir}}/\nhome {{home}}\n'),
    'workspace/.ws/config.template': '[workspace]\n\tname = {{name}}\n\tkind = {{kind}}\n\tgroup = {{group}}\n',
    'workspace/.ws/manifest': '# the packages\n',
    'workspace/.gitignore.template': '/*\n!/README.md\n',
    'workspace/env.sh@unreal-dev': 'export WS_ROOT={{path}}\n',
    'workspace/{{name}}.code-workspace@packages,autoproj': '{\n  "folders": [{"path": "packages"}]\n}\n',
    'workspace/packages/COLCON_IGNORE@autoproj,unreal-dev': '',
    'workspace/scratchpads/COLCON_IGNORE@autoproj,unreal-dev': '',
    'workspace/docs/adr/README.md': '# ADRs\n{{#packages}}\neach package builds on its own\n{{/packages}}\n',
    'workspace/docs-x/README.md': 'x\n',
    'workspace/.claude/README.md': '# .claude of {{name}}\n',
    'instance/.ws/config.template': '[workspace]\n\tname = {{name}}\n\tkind = instance\n[role "plan"]\n\tpath = plans/\n',
    'instance/README.md': '# the instance {{name}} at {{path}}\n',
}
EXECUTABLE = ('package/bin/run.sh',)
EMPTY_FOLDERS = ('package/empty', 'workspace/archived', 'workspace/a-b/c')

# A `claude` that logs its arguments and folder, and fails when CLAUDE_FAIL names its first argument after `plugin`.
FAKE_CLAUDE = ('#!/bin/sh\necho "claude $* (in $PWD)" >>"$HOME/claude.log"\n'
               '[ "$2" = "${CLAUDE_FAIL:-}" ] && { echo "claude: $2 failed" >&2; exit 3; }\necho "noise on stdout"\n')


def make_instance(home: Path) -> None:
    from conftest import make_workspace
    ws = home / 'ws'
    make_workspace(ws, 'hub-1', 'instance', extra='[workspace "robots-sim"]\n\tpath = robots/robots-sim\n'
                                                 '[workspace "renderer"]\n\tpath = renderer\n')
    make_workspace(ws / 'robots' / 'robots-sim', 'robots-sim', 'autoproj', 'robots')
    make_workspace(ws / 'renderer', 'renderer', 'packages')
    (ws / 'robots' / 'notes').mkdir(parents=True)


def build(home: Path) -> dict[str, str]:
    """The world under home; returns the environment of a run (HOME, WS_DATA, PATH with the fake claude...)."""
    make_instance(home)
    data = home / 'data'
    for rel, text in TEMPLATES.items():
        path = data / 'templates' / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
        if rel in EXECUTABLE:
            path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    for rel in EMPTY_FOLDERS:
        (data / 'templates' / rel).mkdir(parents=True, exist_ok=True)
    bin_dir = home / 'bin'
    bin_dir.mkdir()
    (bin_dir / 'claude').write_text(FAKE_CLAUDE)
    (bin_dir / 'claude').chmod(0o755)
    return {'HOME': str(home), 'WS_DATA': str(data), 'PATH': f'{bin_dir}:/usr/bin:/bin', 'LANG': 'C.UTF-8',
            'TZ': 'UTC', 'GIT_CONFIG_GLOBAL': str(home / 'gitconfig'), 'GIT_CONFIG_NOSYSTEM': '1'}


# --- what a case sets up beyond the world ----------------------------------------------------------------------------

def _touch(path: Path, text: str = '') -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def renderer_src(home: Path) -> None:
    """Packages under renderer/src (kind packages: every folder directly under src/ too)."""
    src = home / 'ws/renderer/src'
    for rel in ('tool/lib/x', 'ros/sub/package.xml', 'a-b/README.md', 'a/package.xml', '.hidden/x', 'Zeta/x',
                'Proj/Proj.uproject', 'Proj/Plugins/Beta/Beta.uplugin', 'deep/1/2/3/package.xml',
                'deep/1/2/package.xml', 'web/node_modules/m/package.xml', 'game/Content/c/package.xml'):
        _touch(src / rel)


def robots_src(home: Path) -> None:
    """Packages under robots-sim/src (kind autoproj: only folders with a package.xml, .uproject or .uplugin)."""
    src = home / 'ws/robots/robots-sim/src'
    for rel in ('nav/package.xml', 'plain/README.md', 'drivers/lidar/package.xml', 'drivers/cam/package.xml',
                'tools/nav/package.xml', 'Intermediate/i/package.xml'):
        _touch(src / rel)


def renderer_manifest(home: Path) -> None:
    """renderer with a manifest: tool linked, a-b not linked yet, gone missing, packages/old a stray link,
    packages/real a folder, packages/.dot a hidden stray link, a comment in the manifest."""
    renderer_src(home)
    root = home / 'ws/renderer'
    _touch(root / '.ws/manifest', '# the packages\n[package "tool"]\n\tpath = src/tool\n[package "a-b"]\n'
                                  '\t# a comment\n\tpath = src/a-b\n[package "gone"]\n\tpath = src/gone\n'
                                  '[package "real"]\n\tpath = src/a\n')
    packages = root / 'packages'
    packages.mkdir()
    os.symlink('../src/tool', packages / 'tool')
    os.symlink('../src/a', packages / 'old')
    os.symlink('../src/a', packages / '.dot')
    (packages / 'real').mkdir()


def renderer_links(home: Path) -> None:
    """renderer without a manifest, its packages/ holding links (the selection before .ws/manifest)."""
    renderer_src(home)
    packages = home / 'ws/renderer/packages'
    packages.mkdir()
    os.symlink('../src/tool', packages / 'tool')
    os.symlink('../src/ros/sub', packages / 'sub')
    os.symlink('/elsewhere', packages / 'outside')
    _touch(packages / 'file')


def robots_manifest(home: Path) -> None:
    robots_src(home)
    _touch(home / 'ws/robots/robots-sim/.ws/manifest', '[package "nav"]\n\tpath = src/nav\n')


def code_workspace(home: Path) -> None:
    _touch(home / 'ws/renderer/renderer.code-workspace',
           '{\n  "folders": [\n    {"path": "packages"}\n  ],\n  "settings": {"é": 1}\n}\n')


def code_workspace_listed(home: Path) -> None:
    _touch(home / 'ws/renderer/renderer.code-workspace', '{"folders": [{"path": "src/tool-a"}]}\n')


def code_workspace_broken(home: Path) -> None:
    _touch(home / 'ws/renderer/renderer.code-workspace', '{\n  // a comment\n  "folders": []\n}\n')


def workspace_template(home: Path) -> None:
    _touch(home / 'ws/renderer/templates/package/README.md', '# {{name}} (mine)\n')


def instance_template(home: Path) -> None:
    _touch(home / 'ws/templates/workspace/README.md', '# {{name}} of the instance\n')


def no_templates(home: Path) -> None:
    import shutil
    shutil.rmtree(home / 'data/templates')


def existing_files(home: Path) -> None:
    """A folder where the new workspace goes, holding some of the template's files and a repository."""
    target = home / 'ws/team/fresh'
    _touch(target / 'README.md', 'mine\n')
    _touch(target / 'docs/adr/README.md', 'mine too\n')
    (target / '.git').mkdir(parents=True)
    _touch(target / '.git/HEAD', 'ref: refs/heads/trunk\n')


def listed_only(home: Path) -> None:
    with open(home / 'ws/.ws/config', 'a') as config:
        config.write('[workspace "ghost"]\n\tpath = nowhere/ghost\n')


def home_not_instance(home: Path) -> None:
    import shutil
    shutil.rmtree(home / 'ws/.ws')


def settings_present(home: Path) -> None:
    _touch(home / 'ws/team/fresh/.claude/settings.json',
           '{\n  "permissions": {"allow": ["Bash(ls:*)"]},\n  "env": {"OTEL_LOGS_EXPORTER": "otlp"}\n}\n')


def both(*steps: Callable[[Path], None]) -> Callable[[Path], None]:
    def run(home: Path) -> None:
        for step in steps:
            step(home)
    return run


def nothing(home: Path) -> None:
    pass


# --- the cases: (name, argv, environ, setup, shown) -------------------------------------------------------------------
# shown: folders or files below home whose content the case records (a folder: every file and link in it).

R = ['-C', 'renderer']
RS = ['-C', 'robots-sim']
NP = '--no-plugins'
CASES = [
    # ws manifest
    ('manifest-help', ['manifest', '--help'], {}, nothing, []),
    ('manifest-unknown', [*R, 'manifest', 'frob'], {}, nothing, []),
    ('manifest-outside', ['manifest', 'list'], {}, nothing, []),
    ('manifest-list-none', [*R, 'manifest'], {}, renderer_src, []),
    ('manifest-list', [*R, 'manifest', 'list'], {}, renderer_manifest, []),
    ('manifest-list-active', ['manifest', 'list'], {'WS_ACTIVE': '<home>/ws/renderer'}, renderer_manifest, []),
    ('manifest-available', [*R, 'manifest', 'available'], {}, renderer_manifest, []),
    ('manifest-available-autoproj', [*RS, 'manifest', 'available'], {}, robots_manifest, []),
    ('manifest-available-empty', [*RS, 'manifest', 'available'], {}, nothing, []),
    ('manifest-add', [*R, 'manifest', 'add', 'tool', 'Beta', 'deep'], {}, renderer_src,
     ['ws/renderer/.ws', 'ws/renderer/packages']),
    ('manifest-add-unknown', [*R, 'manifest', 'add', 'nope', 'Zeta', 'other'], {}, renderer_manifest,
     ['ws/renderer/.ws/manifest', 'ws/renderer/packages']),
    ('manifest-add-none', [*R, 'manifest', 'add'], {}, renderer_src, []),
    ('manifest-add-autoproj', [*RS, 'manifest', 'add', 'lidar', 'nav'], {}, robots_src,
     ['ws/robots/robots-sim/.ws/manifest', 'ws/robots/robots-sim/packages']),
    ('manifest-add-autoproj-twice', [*RS, 'manifest', 'add', 'nav'], {}, robots_src,
     ['ws/robots/robots-sim/.ws/manifest', 'ws/robots/robots-sim/packages']),
    ('manifest-remove', [*R, 'manifest', 'remove', 'a-b', 'nope', 'tool'], {}, renderer_manifest,
     ['ws/renderer/.ws/manifest', 'ws/renderer/packages']),
    ('manifest-remove-none', [*R, 'manifest', 'remove'], {}, renderer_manifest, []),
    ('manifest-sync', [*R, 'manifest', 'sync'], {}, renderer_manifest, ['ws/renderer/packages']),
    ('manifest-sync-check', [*R, 'manifest', 'sync', '--check'], {}, renderer_manifest, ['ws/renderer/packages']),
    ('manifest-sync-check-clean', [*RS, 'manifest', 'sync', '--check'], {}, robots_manifest, []),
    ('manifest-sync-check-colcon', [*RS, 'manifest', 'sync', '--check'], {}, both(robots_manifest, lambda h: (
        h / 'ws/robots/robots-sim/packages').mkdir() or os.symlink('../src/nav', h / 'ws/robots/robots-sim/packages/nav')),
     []),
    ('manifest-sync-autoproj', [*RS, 'manifest', 'sync'], {}, robots_manifest, ['ws/robots/robots-sim/packages']),
    ('manifest-seed', [*R, 'manifest', 'list'], {}, renderer_links, ['ws/renderer/.ws/manifest']),
    ('manifest-edit', [*R, 'manifest', 'edit'], {'GIT_EDITOR': 'true'}, renderer_src, ['ws/renderer/.ws']),
    # ws package
    ('package-help', ['package', '--help'], {}, nothing, []),
    ('package-none', ['package'], {}, nothing, []),
    ('package-new-help', ['package', 'new', 'x', '--help'], {}, nothing, []),
    ('package-unknown', ['package', 'make'], {}, nothing, []),
    ('package-new-no-name', [*R, 'package', 'new'], {}, nothing, []),
    ('package-bad-name', [*R, 'package', 'new', 'Tool_C'], {}, nothing, []),
    ('package-bad-kind', [*R, 'package', 'new', 'x', '--kind', 'Ros'], {}, nothing, []),
    ('package-two-names', [*R, 'package', 'new', 'x', 'y'], {}, nothing, []),
    ('package-kind-no-value', [*R, 'package', 'new', 'x', '--kind'], {}, nothing, []),
    ('package-unknown-option', [*R, 'package', 'new', 'x', '--frob'], {}, nothing, []),
    ('package-outside', ['package', 'new', 'x'], {}, nothing, []),
    ('package-instance', ['-C', 'hub-1', 'package', 'new', 'x'], {}, nothing, []),
    ('package-autoproj', [*RS, 'package', 'new', 'x'], {}, nothing, []),
    ('package-no-template', [*R, 'package', 'new', 'x', '--kind', 'nope'], {}, nothing, []),
    ('package-exists', [*R, 'package', 'new', 'tool'], {}, renderer_src, []),
    ('package-dry-run', [*R, 'package', 'new', 'tool-a', '--dry-run'], {}, nothing, ['ws/renderer']),
    ('package-new', [*R, 'package', 'new', 'tool-a', '--description', 'Does a | thing & \\ more.'], {}, code_workspace,
     ['ws/renderer']),
    ('package-new-listed', [*R, 'package', 'new', 'tool-a', '-d', 'x'], {}, code_workspace_listed,
     ['ws/renderer/renderer.code-workspace']),
    ('package-new-not-json', [*R, 'package', 'new', 'tool-a'], {}, code_workspace_broken,
     ['ws/renderer/renderer.code-workspace']),
    ('package-new-workspace-template', [*R, 'package', 'new', 'tool-b'], {}, workspace_template,
     ['ws/renderer/src', 'ws/renderer/packages']),
    ('package-new-kind', [*RS, 'package', 'new', 'nav-x', '--kind', 'ros', '-d', 'Navigates.'], {}, robots_src,
     ['ws/robots/robots-sim/src/nav-x', 'ws/robots/robots-sim/.ws', 'ws/robots/robots-sim/packages']),
    ('package-new-kind-not-a-package', [*RS, 'package', 'new', 'bare-x', '--kind', 'bare'], {}, nothing,
     ['ws/robots/robots-sim']),
    ('package-ws-template', [*R, 'package', 'new', 'tool-c'], {'WS_TEMPLATE': '<home>/data/templates/package-ros'},
     nothing, ['ws/renderer/src']),
    ('package-ws-template-missing', [*R, 'package', 'new', 'tool-c'], {'WS_TEMPLATE': '<home>/nowhere'}, nothing, []),
    # ws workspace
    ('workspace-help', ['workspace', '--help'], {}, nothing, []),
    ('workspace-none', ['workspace'], {}, nothing, []),
    ('workspace-unknown', ['workspace', 'make'], {}, nothing, []),
    ('workspace-new-no-name', ['workspace', 'new', '--kind', 'packages'], {}, nothing, []),
    ('workspace-group-slash', ['workspace', 'new', 'g/n', '--kind', 'packages'], {}, nothing, []),
    ('workspace-bad-name', ['workspace', 'new', 'Bad_Name', '--kind', 'packages'], {}, nothing, []),
    ('workspace-bad-group', ['workspace', 'new', 'n', '--group', 'G', '--kind', 'packages'], {}, nothing, []),
    ('workspace-bad-kind', ['workspace', 'new', 'n', '--kind', 'other'], {}, nothing, []),
    ('workspace-no-kind', ['workspace', 'new', 'n'], {}, nothing, []),
    ('workspace-source-packages', ['workspace', 'new', 'n', '--kind', 'packages', '--source', 'https://x/y.git'], {},
     nothing, []),
    ('workspace-exists', ['workspace', 'new', 'renderer', '--kind', 'packages'], {}, nothing, []),
    ('workspace-listed', ['workspace', 'new', 'ghost', '--kind', 'packages'], {}, listed_only, []),
    ('workspace-kind-no-value', ['workspace', 'new', 'n', '--kind'], {}, nothing, []),
    ('workspace-unknown-option', ['workspace', 'new', 'n', '--kind', 'packages', '--frob'], {}, nothing, []),
    ('workspace-two-names', ['workspace', 'new', 'n', 'm', '--kind', 'packages'], {}, nothing, []),
    ('workspace-no-template', ['workspace', 'new', 'n', '--kind', 'packages'], {}, no_templates, []),
    ('workspace-template-missing', ['workspace', 'new', 'n', '--kind', 'packages'],
     {'WS_TEMPLATE': '<home>/nowhere'}, nothing, []),
    ('workspace-instance-exists', ['workspace', 'new', 'hub-2', '--kind', 'instance'], {}, nothing, []),
    ('workspace-path-holds-one', ['workspace', 'new', 'n', '--kind', 'packages', '--path', 'ws/renderer'], {}, nothing,
     []),
    ('workspace-dry-run', ['workspace', 'new', 'fresh', '--group', 'team', '--kind', 'autoproj', '--dry-run'], {},
     nothing, ['ws/team', 'ws/.ws/config']),
    ('workspace-new-packages', ['workspace', 'new', 'fresh', '--group', 'team', '--kind', 'packages', NP], {},
     nothing, ['ws/team/fresh', 'ws/.ws/config']),
    ('workspace-new-autoproj', ['workspace', 'new', 'fresh', '--group', 'team', '--kind', 'autoproj', '--source',
                                'git@github.com:org/the_conf.git', '--url',
                                'https://github.com/someone/ws-fresh.git', NP], {},
     nothing, ['ws/team/fresh', 'ws/.ws/config']),
    ('workspace-new-unreal', ['workspace', 'new', 'solo', '--kind', 'unreal-dev', '--source',
                              'https://example.com/org/the_conf.git', '--branch', 'b1', '--url',
                              'git@github.com:someone/ws-solo.git', NP], {},
     nothing, ['ws/solo', 'ws/.ws/config']),
    ('workspace-new-unreal-source-path', ['workspace', 'new', 'solo', '--kind', 'unreal-dev', '--source',
                                          'https://example.com/org/the_conf', '--source-path', 'conf', '--url',
                                          'https://gitlab.com/x/y.git', NP], {},
     nothing, ['ws/solo/README.md', 'ws/solo/.ws/config', 'ws/.ws/config']),
    ('workspace-new-autoproj-no-source', ['workspace', 'new', 'bare', '--kind', 'autoproj', NP], {},
     nothing, ['ws/bare/README.md']),
    ('workspace-new-outside', ['workspace', 'new', 'away', '--kind', 'packages', '--path', 'elsewhere/away', NP],
     {}, nothing, ['elsewhere/away/README.md', 'ws/.ws/config']),
    ('workspace-new-no-instance', ['workspace', 'new', 'loner', '--kind', 'packages', NP], {}, home_not_instance,
     ['ws/loner/README.md']),
    ('workspace-new-existing-files', ['workspace', 'new', 'fresh', '--group', 'team', '--kind', 'packages', NP], {},
     existing_files, ['ws/team/fresh']),
    ('workspace-new-settings', ['workspace', 'new', 'fresh', '--group', 'team', '--kind', 'packages', NP], {},
     settings_present, ['ws/team/fresh/.claude']),
    ('workspace-new-instance-template', ['workspace', 'new', 'fresh', '--kind', 'packages', NP], {},
     instance_template, ['ws/fresh']),
    ('workspace-new-plugins', ['workspace', 'new', 'fresh', '--kind', 'packages'], {}, nothing,
     ['claude.log', 'ws/fresh/.claude']),
    ('workspace-new-plugins-fail', ['workspace', 'new', 'fresh', '--kind', 'packages'], {'CLAUDE_FAIL': 'install'},
     nothing, ['claude.log', 'ws/fresh/.claude']),
    ('workspace-new-instance', ['workspace', 'new', 'hub-2', '--kind', 'instance', '--path', 'hub-2'], {}, nothing,
     ['hub-2', 'ws/.ws/config']),
    ('workspace-new-instance-home', ['workspace', 'new', 'hub-0', '--kind', 'instance', '--group', 'g'], {},
     home_not_instance, ['ws/.ws', 'ws/README.md']),
]


# --- the record ------------------------------------------------------------------------------------------------------

def environ(case, home: Path) -> dict[str, str]:
    return {key: value.replace('<home>', str(home)) for key, value in case[2].items()}


def normalize(text: str, home: Path) -> str:
    """The home folder and today's date (the packages' {{date}})."""
    return text.replace(str(home), '<home>').replace(datetime.date.today().isoformat(), '<date>')


def snapshot(home: Path, rel: str) -> list[str]:
    """What a case shows of a file or folder: each folder, link and file below it, sorted, with its text; a
    repository's .git as its HEAD only."""
    top = home / rel
    if not top.exists() and not top.is_symlink():
        return [f'--- none {rel}\n']
    parts: list[str] = []

    def one(path: Path) -> None:
        name = path.relative_to(home).as_posix()
        if path.is_symlink():
            parts.append(f'--- link {name} -> {os.readlink(path)}\n')
        elif path.is_dir():
            if path.name == '.git':
                head = path / 'HEAD'
                parts.append(f'--- git {name} {head.read_text().strip() if head.exists() else "(no HEAD)"}\n')
                return
            parts.append(f'--- dir {name}/\n')
            for child in sorted(path.iterdir(), key=lambda p: p.name):
                one(child)
        else:
            mode = ' (executable)' if os.access(path, os.X_OK) else ''
            parts.append(f'--- file {name}{mode}\n')
            parts.append(normalize(path.read_text(), home))
            if parts[-1] and not parts[-1].endswith('\n'):
                parts.append('\n--- (no last newline)\n')
    one(top)
    return parts


def report(code: int, out: str, err: str, home: Path, shown: list[str]) -> str:
    parts = [f'exit {code}\n', '--- stdout\n', normalize(out, home), '--- stderr\n', normalize(err, home)]
    for rel in shown:
        parts += snapshot(home, rel)
    return ''.join(parts)


def strip_script_lines(text: str) -> str:
    """bash's own messages name the script and its line: `<path>/ws-package: line 31: 2: --kind needs a value`."""
    return re.sub(r'^\S*/ws-(\w+): line \d+: ', r'ws-\1: ', text, flags=re.M)
