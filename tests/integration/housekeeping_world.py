"""A made-up instance for `ws housekeeping`, and its cases: the world record_housekeeping.py recorded the bash command
on, and test_housekeeping_recorded.py runs the port on.

The instance hub-1 (the conftest's: robots-sim of kind autoproj in the group robots, renderer of kind packages) gets
the template's [link] sections, and each workspace something for every step to find: a manifest out of step with
packages/, folders without COLCON_IGNORE, an isolated workspace, an index missing a file, a broken link, a PR draft, a
handoff, a closed request past the kept days, a report listing a package of the other workspace.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

NOW = 1792497600  # 2026-10-20T12:00:00Z: the handoff's date

LINKS = '''[link "plans"]
\tat = plans/<ws path>
\tto = <ws path>/plans
\teach = workspace
[link "prs"]
\tat = prs/<ws path>
\tto = <ws path>/prs
\teach = workspace
[link "experiments"]
\tat = experiments/<ws>.<report>
\tto = <ws path>/repports/<report>
\teach = report
'''

FAKE_GH = '#!/bin/sh\necho https://github.com/someone/draw/pull/7\n'


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def make_instance(home: Path) -> Path:
    """The conftest's instance (the recording runs without pytest)."""
    def workspace(root: Path, name: str, kind: str, group: str = '', extra: str = '') -> None:
        group_line = f'\tgroup = {group}\n' if group else ''
        write(root / '.ws' / 'config', f'[workspace]\n\tname = {name}\n\tkind = {kind}\n{group_line}{extra}')
    ws = home / 'ws'
    workspace(ws, 'hub-1', 'instance', extra='[workspace "robots-sim"]\n\tpath = robots/robots-sim\n'
                                             '[workspace "renderer"]\n\tpath = renderer\n')
    workspace(ws / 'robots' / 'robots-sim', 'robots-sim', 'autoproj', 'robots')
    workspace(ws / 'renderer', 'renderer', 'packages')
    (ws / 'robots' / 'notes').mkdir(parents=True)
    return ws


def build(home: Path) -> dict[str, Path]:
    """Fills the instance at home/ws (made by the conftest's fixture, or by make_instance); returns its paths."""
    ws = home / 'ws'
    sim, renderer = ws / 'robots' / 'robots-sim', ws / 'renderer'
    with open(ws / '.ws' / 'config', 'a') as config:
        config.write(LINKS)

    # renderer: a manifest out of step with packages/, an isolated workspace, indexes, a broken link, a draft...
    with open(renderer / '.ws' / 'config', 'a') as config:
        config.write('\tisolated = true\n')
    write(renderer / '.ws' / 'manifest', '[package "draw"]\n\tpath = src/draw\n')
    (renderer / 'src' / 'draw').mkdir(parents=True)
    (renderer / 'src' / 'old').mkdir(parents=True)
    (renderer / 'packages').mkdir()
    os.symlink('../src/old', renderer / 'packages' / 'old')
    write(renderer / 'README.md', '# renderer\n\n- [the plan](plans/draw/plan.md)\n- [gone](docs/gone.md)\n')
    write(renderer / 'plans' / 'README.md', '# Plans\n\n- [the plan](draw/plan.md)\n')
    write(renderer / 'plans' / 'draw' / 'plan.md', '# Draw plan\n')
    write(renderer / 'plans' / 'draw' / 'other.md', '# Another plan\n')
    write(renderer / 'issues' / 'draw' / '0001-slow.md', '# Slow\n')
    write(renderer / 'prs' / 'README.md', '# PR drafts\n\n- [feat-x](draw/feat-x.md)\n')
    write(renderer / 'prs' / 'draw' / 'feat-x.md', '---\nbranch: feat-x\n---\n# Feat x\n')
    handoff = write(renderer / '.claude' / 'handoffs' / 'draw-next.md', '# Next\n')
    os.utime(handoff, (NOW, NOW))
    write(renderer / '.claude' / 'handoffs' / 'README.md', '# Handoffs\n')
    write(renderer / '.ws' / 'agents' / 'requests' / 'renderer' / '20260101T000000Z-aaaa.md',
          '---\nfor: renderer\nfrom: robots-sim\nasked: 2026-01-01T00:00:00Z\nstate: done\n'
          'done: 2026-01-02T00:00:00Z\n---\nDo it.\n')
    write(renderer / 'repports' / 'README.md', '# Reports\n')
    write(renderer / 'repports' / 'draw' / 'README.md', '# draw reports\n')

    # robots-sim: folders without COLCON_IGNORE, no env.sh, a report listing renderer's package
    (sim / 'plans').mkdir()
    write(sim / 'docs' / 'README.md', '# Docs\n')
    write(sim / 'repports' / 'arm-run' / 'README.md', '---\npackages: [arm, renderer/draw]\n---\n# Arm run\n')
    write(sim / 'repports' / 'arm' / 'README.md', '# arm reports\n\n- [the run](../arm-run/)\n')
    return {'ws': ws, 'robots-sim': sim, 'renderer': renderer}


def with_gh(home: Path, paths: dict) -> dict:
    """renderer's src/draw a clone of someone/draw, and a gh on PATH that finds feat-x's PR posted."""
    draw = paths['renderer'] / 'src' / 'draw'
    subprocess.run(['git', 'init', '-q', str(draw)], check=True)
    subprocess.run(['git', '-C', str(draw), 'remote', 'add', 'origin', 'git@github.com:someone/draw.git'], check=True)
    gh = write(home / 'bin' / 'gh', FAKE_GH)
    gh.chmod(0o755)
    return {'PATH': f'{home / "bin"}:/usr/bin:/bin'}


def gh_unused(home: Path, paths: dict) -> dict:
    """A gh on PATH that no lookup may call (src/draw is no clone of a GitHub repository): the case needs one
    installed, not the machine's."""
    gh = write(home / 'bin' / 'gh', '#!/bin/sh\necho "gh called: $*" >&2\nexit 1\n')
    gh.chmod(0o755)
    return {'PATH': f'{home / "bin"}:/usr/bin:/bin'}


def ready(home: Path, paths: dict) -> dict:
    """renderer with nothing left to fix: run housekeeping once, then add the missing rows and fix the link."""
    renderer = paths['renderer']
    os.unlink(renderer / 'packages' / 'old')
    os.symlink('../src/draw', renderer / 'packages' / 'draw')
    write(renderer / 'README.md', '# renderer\n\n- [the plan](plans/draw/plan.md)\n')
    write(renderer / 'plans' / 'README.md', '# Plans\n\n- [the plan](draw/plan.md)\n- [other](draw/other.md)\n')
    write(renderer / 'issues' / 'README.md', '# Issues\n\n- [slow](draw/0001-slow.md)\n')
    (renderer / '.ws' / 'agents' / 'requests' / 'renderer' / '20260101T000000Z-aaaa.md').unlink()
    write(renderer / '.claude' / 'settings.local.json', '{\n  "claudeMdExcludes": [\n    "' + str(paths['ws']) +
          '/CLAUDE.md",\n    "' + str(paths['ws']) + '/.claude/rules/**"\n  ]\n}\n')
    return {}


def bad_settings(home: Path, paths: dict) -> dict:
    """renderer's settings.local.json is not JSON."""
    write(paths['renderer'] / '.claude' / 'settings.local.json', '{not json\n')
    return {}


def not_isolated(home: Path, paths: dict) -> dict:
    """renderer no longer isolated, its settings still leaving the instance out, with an entry of the user's."""
    config = paths['renderer'] / '.ws' / 'config'
    config.write_text(config.read_text().replace('\tisolated = true\n', ''))
    write(paths['renderer'] / '.claude' / 'settings.local.json', '{"claudeMdExcludes": ["/mine/CLAUDE.md", "' +
          str(paths['ws']) + '/CLAUDE.md"], "other": 1}\n')
    return {}


def instance_done(home: Path, paths: dict) -> dict:
    """The instance after its links were made, renderer's draw index linking the arm run."""
    write(paths['renderer'] / 'repports' / 'draw' / 'README.md',
          '# draw reports\n\n- [arm run](../../../robots/robots-sim/repports/arm-run/)\n')
    os.makedirs(paths['ws'] / 'plans' / 'robots')
    os.symlink('../renderer/plans', paths['ws'] / 'plans' / 'renderer')
    os.symlink('../../robots/robots-sim/plans', paths['ws'] / 'plans' / 'robots' / 'robots-sim')
    os.makedirs(paths['ws'] / 'prs')
    os.symlink('../renderer/prs', paths['ws'] / 'prs' / 'renderer')
    os.makedirs(paths['ws'] / 'experiments')
    for name, rel in (('renderer.draw', '../renderer/repports/draw'),
                      ('robots-sim.arm', '../robots/robots-sim/repports/arm'),
                      ('robots-sim.arm-run', '../robots/robots-sim/repports/arm-run')):
        os.symlink(rel, paths['ws'] / 'experiments' / name)
    write(paths['renderer'] / '.claude' / 'settings.local.json', '{\n  "claudeMdExcludes": [\n    "' +
          str(paths['ws']) + '/CLAUDE.md",\n    "' + str(paths['ws']) + '/.claude/rules/**"\n  ],\n'
          '  "permissions": {\n    "additionalDirectories": [\n      "' +
          str(paths['robots-sim'] / 'repports' / 'arm-run') + '"\n    ]\n  }\n}\n')
    return {}


def sessions(home: Path, paths: dict) -> dict:
    """renderer's sessions.json: an entrypoint waiting for a refresh, another not."""
    write(paths['renderer'] / '.claude' / 'sessions.json', json.dumps({
        'entrypoints': {
            'renderer': {'id': 'e0000000-0000-4000-8000-000000000001', 'scope': 'workspace',
                         'created': '2026-10-11T12:00:00',
                         'refresh_requests': [{'reason': 'the setup prompt changed', 'by': 'renderer:docs',
                                               'at': '2026-10-19T10:00:00'}]},
            'renderer/draw': {'id': 'e0000000-0000-4000-8000-000000000002', 'scope': 'draw',
                              'created': '2026-10-12T12:00:00'}},
        'forks': {}}, indent=2) + '\n')
    return {}


def env_sh(older: bool):
    def setup(home: Path, paths: dict) -> dict:
        """robots-sim's env.sh and its buildconf, env.sh written before or after the buildconf."""
        sim = paths['robots-sim']
        env, manifest = write(sim / 'env.sh', '# env\n'), write(sim / 'autoproj' / 'manifest', 'layout:\n')
        write(sim / 'autoproj' / 'overrides.yml', '---\n')
        os.utime(sim / 'autoproj' / 'overrides.yml', (NOW - 500, NOW - 500))
        os.utime(manifest, (NOW, NOW))
        os.utime(env, (NOW - 100, NOW - 100) if older else (NOW + 100, NOW + 100))
        return {}
    return setup


def unreal(home: Path, paths: dict) -> dict:
    """robots-sim of kind unreal-dev: COLCON_IGNORE is checked, env.sh is not."""
    config = paths['robots-sim'] / '.ws' / 'config'
    config.write_text(config.read_text().replace('kind = autoproj', 'kind = unreal-dev'))
    (paths['robots-sim'] / 'archived').mkdir()
    write(paths['robots-sim'] / 'plans' / 'COLCON_IGNORE', '')
    return {}


def no_manifest(home: Path, paths: dict) -> dict:
    """renderer without its manifest, packages/ still holding a link."""
    (paths['renderer'] / '.ws' / 'manifest').unlink()
    return {}


def many_broken(home: Path, paths: dict) -> dict:
    """renderer's README with 17 broken links: 15 shown, the rest counted."""
    write(paths['renderer'] / 'README.md', '# renderer\n\n' + ''.join(f'- [gone {n}](docs/gone-{n}.md)\n'
                                                                      for n in range(17)))
    return {}


def no_setup(home: Path, paths: dict) -> dict:
    return {}


SETTINGS = 'renderer/.claude/settings.local.json'

# (name, ws arguments, a setup on the world returning environment to add, the files shown after the run)
CASES = [
    ('help', ['housekeeping', '--help'], no_setup, []),
    ('bad-argument', ['-C', 'renderer', 'housekeeping', '--bogus'], no_setup, []),
    ('no-workspace', ['housekeeping'], no_setup, []),
    ('instance-check', ['-C', 'hub-1', 'housekeeping', '--check', '--no-gh'], no_setup, [SETTINGS]),
    ('instance', ['-C', 'hub-1', 'housekeeping', '--no-gh'], no_setup, [SETTINGS]),
    ('instance-done', ['-C', 'hub-1', 'housekeeping', '--check', '--no-gh'], instance_done, [SETTINGS]),
    ('renderer-check', ['-C', 'renderer', 'housekeeping', '--check', '--no-gh'], no_setup, [SETTINGS]),
    ('renderer', ['-C', 'renderer', 'housekeeping', '--no-gh'], no_setup, [SETTINGS]),
    ('renderer-gh', ['-C', 'renderer', 'housekeeping', '--check'], with_gh, []),
    ('renderer-gh-unused', ['-C', 'renderer', 'housekeeping', '--check'], gh_unused, []),
    ('renderer-ready', ['-C', 'renderer', 'housekeeping', '--check', '--no-gh'], ready, [SETTINGS]),
    ('renderer-bad-settings', ['-C', 'renderer', 'housekeeping', '--no-gh'], bad_settings, [SETTINGS]),
    ('renderer-check-bad-settings', ['-C', 'renderer', 'housekeeping', '--check', '--no-gh'], bad_settings,
     [SETTINGS]),
    ('renderer-not-isolated', ['-C', 'renderer', 'housekeeping', '--no-gh'], not_isolated, [SETTINGS]),
    ('robots-sim-check', ['-C', 'robots-sim', 'housekeeping', '--check', '--no-gh'], no_setup, []),
    ('robots-sim', ['-C', 'robots-sim', 'housekeeping', '--no-gh'], no_setup,
     ['robots/robots-sim/plans/COLCON_IGNORE', 'robots/robots-sim/docs/COLCON_IGNORE']),
    ('robots-sim-env-old', ['-C', 'robots-sim', 'housekeeping', '--check', '--no-gh'], env_sh(True), []),
    ('robots-sim-env-new', ['-C', 'robots-sim', 'housekeeping', '--check', '--no-gh'], env_sh(False), []),
    ('robots-sim-unreal', ['-C', 'robots-sim', 'housekeeping', '--no-gh'], unreal, []),
    ('renderer-sessions', ['-C', 'renderer', 'housekeeping', '--check', '--no-gh'], sessions, []),
    ('renderer-no-manifest', ['-C', 'renderer', 'housekeeping', '--no-gh'], no_manifest, []),
    ('renderer-many-broken', ['-C', 'renderer', 'housekeeping', '--check', '--no-gh'], many_broken, []),
]


def normalize(text: str, home: Path) -> str:
    return text.replace(str(home), '<home>')


def report(code: int, out: str, err: str, shown: dict[str, str | None], made: list[str]) -> str:
    """One case's result as recorded: the exit code, stdout, stderr, the instance's links, then each file shown
    (absent: `none`)."""
    parts = [f'exit {code}\n', '--- stdout\n', out, '--- stderr\n', err, '--- links\n', *(f'{m}\n' for m in made)]
    for rel, text in shown.items():
        parts += [f'--- file {rel}\n', 'none\n' if text is None else text]
    return ''.join(parts)


def files(ws: Path, shown: list[str], home: Path) -> dict[str, str | None]:
    return {rel: normalize((ws / rel).read_text(), home) if (ws / rel).exists() else None for rel in shown}


def links(ws: Path) -> list[str]:
    """The instance's links after a run, `<path> -> <target>`, sorted: part of what a case shows."""
    found = []
    for dirpath, dirnames, filenames in os.walk(ws):
        for entry in dirnames + filenames:
            path = Path(dirpath) / entry
            if path.is_symlink() and not re.search(r'/(src|packages)/', str(path)):
                found.append(f'{path.relative_to(ws)} -> {os.readlink(path)}')
    return sorted(found)
