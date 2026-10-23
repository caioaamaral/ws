#!/usr/bin/env python3
"""Runs fresh headless Claude Code sessions under several setups and scores them on cases.

Usage: claude/eval/session-eval.py [options] [--reference SNAPSHOT] [--out FOLDER] SUITE_DIR
       claude/eval/session-eval.py --summary RESULTS_DIR
       claude/eval/session-eval.py --regrade RESULTS_DIR   (applies the suite's current checks to recorded runs)

A suite is a folder:

  setups/<name>.conf       what a session loads (git-config format, section [setup]):
                             workspace = <name>      the workspace copied (a .ws/config workspace.name under ~/ws)
                             model = <model>         default: Claude Code's default
                             rule = <file>           copied into .claude/rules/ (repeatable)
                             claude-md = <file>      appended to the workspace's CLAUDE.md (repeatable)
                             output-style = <file>   copied into .claude/output-styles/ and selected in settings
                             settings = <file>       JSON merged into .claude/settings.json (repeatable)
                             plugin = <dir>          loaded with --plugin-dir (repeatable)
                             memory = <file>         added to the memory folder and its MEMORY.md (repeatable)
                             remove = <path>         removed from the copy, relative to its root (repeatable)
                             user-file = <src> <dest>  copied into the session's Claude Code folder at <dest>
                                                     (rules/x.md, skills/<plugin>, output-styles/x.md), replacing
                                                     what is there; needs --reference (repeatable)
                             user-settings = <file>  JSON merged into that folder's settings.json; needs --reference
                           Paths are relative to the suite folder, or absolute, or start with ~/. A setup naming
                           only a workspace is what a fresh session of that workspace loads today.
  cases/<name>/prompt.md   the first (and only) message
  cases/<name>/case.conf   [case] setups = <glob>... (default *), runs = N (default 3), max-turns = N (default 20),
                           tools = <list> (passed to --tools; empty for none), document = <path> (the file the
                           session writes, inside the workspace copy: kept as document.md and graded instead of
                           the final reply; missing, the run fails every check and is marked "document": "missing");
                           one [check "<name>"] section per check, with one of:
                             judge = <yes/no question>  asked to the judge model (sonnet) about the final reply
                             rate = <question>          the same, answered 1 to 5 (scored 0 to 1)
                           A document's judge and rate checks are asked in one call (per --judge-votes), with a
                           minimal system prompt, once every session of the run has ended.
                             reply = <regex> / reply-not = <regex>    on the final reply
                             tool = <regex> / tool-not = <regex>      on any tool call, as "<Tool> <input JSON>"
                             skill = <name>             the session invoked that skill
                           In values, write a backslash as \\\\ and a double quote as \\" (git-config quoting).

Each run starts in a fresh copy of the workspace: its files and git folders, except build trees and logs (left as
empty folders), files over 256 KiB (left as empty files) and nested workspaces; the CLAUDE.md files of its parent
folders under the home folder, and its memory folder, laid out at the same path below a temporary folder, so Claude
Code loads the same CLAUDE.md chain, rules, memory, settings and plugins as a real session there.

The reference is the state of ~/ws and ~/.claude the sessions run in: by default ~/snapshot/ws/current, a link to the
live ~/ws (the user-level files are then the real ~/.claude). With --reference ~/snapshot/ws/<stamp>.tar.gz, a state
saved by an earlier run: the workspace copy takes from it what the archive holds (.ws/, .claude/, markdown documents;
the whole tooling for ~/ws), the rest (sources) from the live workspace, and the session gets its own Claude Code
folder (CLAUDE_CONFIG_DIR) with the archive's rules, skills and settings, its `ws` plugins, and a copy of the live
login (.credentials.json, plugin records), removed with the run. The session runs with
the default permission mode: what it would need permission for (writes, most commands, files outside the copy) is
denied and recorded, so nothing outside the copy changes.

Results go to FOLDER/<stamp>/ (default SUITE_DIR/results/): run.json (the suite, the reference, the options), results.jsonl (one line per run: score, checks, tokens at start, tokens and
API-equivalent cost of the run, plan usage after it, skills invoked, permission denials), runs/<setup>/<case>/<n>/
(stream.jsonl, the session's events, a link into <workspace>/metrics/raw/transcripts/<results>/ when the results
are in a workspace, <results> being the results folder's path in the workspace with its slashes as dashes;
reply.txt), summary.md and context.md (every file the sessions load, with its
hash). When the run starts it also saves a copy of the configuration and state of ~/ws and ~/.claude as
~/snapshot/ws/<stamp>.tar.gz ($SNAPSHOT_DIR), next to the link ~/snapshot/ws/current to the live ~/ws: the save points
runs are compared against. Each run and regrade is also appended to the
ledger ($EVAL_LEDGER, default eval-ledger.jsonl two levels above the results folder: next to the reports, so it
moves with them; its paths are relative to it): the sessions' and the judges' cost, judge calls, tokens, mean score, and the plan's usage just before and after; --dry-run (and every run, when it starts)
estimates the coming run from it: each planned session from past ones (same setup and case; else the setup's ratio
to the others times the case; else same case, else the suite), the judges from the measured cost per call, and the
plan points as the range of points per USD measured. Two guards act on that expectation while the run goes: a
session is killed the moment its tokens pass --session-factor times its expectation (or its estimated cost passes
--session-max-usd), and no new session starts once those finished cost --max-overrun times theirs (test-guards.py
tests both). Plan usage is the utilization of the 5-hour and 7-day
windows that Claude Code reports with each reply (rate_limit_event).
"""

import argparse
import atexit
import contextlib
import concurrent.futures
import datetime
import fnmatch
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import uuid
from pathlib import Path

HOME = Path.home()
WS_HOME = Path(os.environ.get('WS_HOME', HOME / 'ws'))
SNAPSHOTS = Path(os.environ.get('SNAPSHOT_DIR', HOME / 'snapshot' / 'ws'))   # saved states of ~/ws; current: the live one
LEDGER = None   # one line per run, regrade or judge test: see ledger_path()
SUITES = Path(os.environ['EVAL_SUITES']) if os.environ.get('EVAL_SUITES') else None   # where moved suites are


def workspace_of(path):
    """The nearest folder above `path` that holds .ws/config, or None."""
    return next((p for p in Path(path).parents if (p / '.ws' / 'config').is_file()), None)


def store_transcript(path, results):
    """Moves a session's transcript (stream.jsonl) out of the results folder, into the workspace's metrics store next
    to the sessions' transcripts, and leaves a relative link where it was: the transcripts hold every prompt and reply,
    and stay out of the reports' repositories. The store is <workspace>/metrics/raw/transcripts/<results>/<its path in
    the results folder>, <results> being the results folder's path in the workspace with its slashes as dashes (the
    form Claude Code gives a project's folder), so two suites of the same name never share it. A new link is ignored
    by the workspace's .gitignore (results/**/stream.jsonl): `git add -f` it. Results outside a workspace keep the
    file, and so does a run whose move fails or whose place in the store is taken (with a warning)."""
    path = Path(path).parent.resolve() / Path(path).name
    results = Path(results).resolve()
    root = workspace_of(path)
    if root is None or path.is_symlink() or not path.is_file():
        return
    name = '-'.join(results.relative_to(root).parts)
    target = root / 'metrics' / 'raw' / 'transcripts' / name / path.relative_to(results)
    try:
        if target.exists():
            raise FileExistsError(f'{target} exists')
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(path, target)
        path.symlink_to(os.path.relpath(target, path.parent))
    except OSError as error:
        print(f'session-eval: {path} kept in the results, not moved to the metrics store: {error}', file=sys.stderr)


def transcript_path(path):
    """`path`, or for a link into the metrics store that broke when its results folder moved (a report archived one
    level deeper), the same file of the store found from the workspace that now holds the link."""
    path = Path(path)
    if not path.is_symlink() or path.exists():
        return path
    link, root = os.readlink(path), workspace_of(path.parent.resolve() / path.name)
    at = link.find('metrics/raw/')
    return root / link[at:] if root is not None and at >= 0 and (root / link[at:]).is_file() else path


def ledger_path(results_root):
    """$EVAL_LEDGER, else eval-ledger.jsonl in the folder that holds the reports, two levels above the results
    folder (<experiments>/<report>/results): the ledger moves with the experiments."""
    return Path(os.environ['EVAL_LEDGER']) if os.environ.get('EVAL_LEDGER') else \
        results_root.resolve().parent.parent / 'eval-ledger.jsonl'


def stored(path):
    """A path as the ledger keeps it: relative to the ledger's folder when below it, so both can move together."""
    path = Path(path).resolve()
    return str(path.relative_to(LEDGER.parent)) if path.is_relative_to(LEDGER.parent) else str(path)


def resolved(path):
    return Path(path) if Path(path).is_absolute() else LEDGER.parent / path
EMPTY = ['build', 'install', 'log', '.cache', 'scratchpads']   # copied as empty folders: build trees, logs and
                                                               # scratch files, which sessions are not judged on
# .git/lfs: Git LFS keeps large files' contents there (gigabytes of assets); the copy has those files as empty
# placeholders anyway, and history, branches and diffs work without it.
EXCLUDES = [f'/{d}' for d in EMPTY] + ['node_modules', '__pycache__', '.venv', 'Binaries', 'Intermediate',
                                       'DerivedDataCache', 'Saved', '.git/lfs']
MAX_FILE = '256k'
# The calling session's variables would steer the hooks and the CLI of the sessions under test.
DROP_ENV = re.compile(r'^(CLAUDECODE|CLAUDE_CODE_.*|CLAUDE_PID|CLAUDE_EFFORT|CLAUDE_PROJECT_DIR|WS_(?!HOME$).*)$')


def hide_placeholders(copy, names):
    """Marks the placeholders of tracked files assume-unchanged in their repositories, so that `git status` in the copy
    is as clean as in the workspace: git would read an empty file where it expects the real one as a change.
    Not skip-worktree: a sparse checkout clears that mark on every file present."""
    by_repo = {}
    for name in names:
        path = copy / name
        repo = next((d for d in path.parents if (d / '.git').exists() or d == copy), copy)
        if (repo / '.git').exists():
            by_repo.setdefault(repo, []).append(str(path.relative_to(repo)))
    for repo, paths in by_repo.items():
        git = ['git', '--literal-pathspecs', '-C', str(repo)]
        for start in range(0, len(paths), 500):
            listed = subprocess.run(git + ['ls-files', '-z', '--', *paths[start:start + 500]], capture_output=True,
                                    text=True).stdout.split('\0')
            tracked = [path for path in listed if path]
            if tracked:
                subprocess.run(git + ['update-index', '--assume-unchanged', '--', *tracked], check=True)


def config_list(path):
    done = subprocess.run(['git', 'config', '-f', str(path), '--list'], capture_output=True, text=True)
    if done.returncode:
        sys.exit(f'{path}: {done.stderr.strip()}')
    return done.stdout


def git_config(path, key, all_values=False):
    config_list(path)
    args = ['git', 'config', '-f', str(path), '--get-all' if all_values else '--get', key]
    out = subprocess.run(args, capture_output=True, text=True).stdout.splitlines()
    return out if all_values else (out[0] if out else None)


def sections(path, kind):
    out = config_list(path)
    found = {}
    for line in out.splitlines():
        key, _, value = line.partition('=')
        if key.startswith(kind + '.') and key.count('.') >= 2:
            name, option = key[len(kind) + 1:].rsplit('.', 1)
            found.setdefault(name, []).append((option, value))
    return found


def workspace_roots(top, depth=2):
    """Folders holding a .ws/config, `top` included, at most `depth` levels below it."""
    roots, level = [], [top]
    for _ in range(depth + 1):
        roots += [d for d in level if (d / '.ws' / 'config').is_file()]
        level = [c for d in level for c in sorted(d.iterdir()) if c.is_dir() and not c.name.startswith('.')]
    return roots


def workspaces():
    return {git_config(root / '.ws' / 'config', 'workspace.name'): root for root in workspace_roots(WS_HOME)}


def project_dir(path, config=None):
    return (config or HOME / '.claude') / 'projects' / re.sub(r'[^A-Za-z0-9]', '-', str(path))


def child_env():
    return {key: value for key, value in os.environ.items() if not DROP_ENV.match(key)} | {'WS_HOME': str(WS_HOME)}


class State:
    """The state the sessions run in: the live ~/ws and ~/.claude, or one saved in a snapshot archive."""

    def __init__(self, reference):
        path = Path(os.path.expanduser(str(reference)))
        self.live = path.resolve() == WS_HOME.resolve()
        self.name = 'current' if self.live else path.name
        self.root = None
        if not self.live:
            if not path.is_file():
                sys.exit(f'no snapshot {path} (and it is not the live ~/ws)')
            self.root = Path(tempfile.mkdtemp(prefix='session-eval-reference.'))
            subprocess.run(['tar', '-xzf', str(path), '-C', str(self.root)], check=True)

    def saved(self, path):
        """Where a live path under the home folder is in the state."""
        return Path(path) if self.live else self.root / Path(path).relative_to(HOME)

    def config(self, folder):
        """A Claude Code folder for one session in a saved state (None for the live one): the saved user-level files,
        the live login and plugin records, the `ws` marketplace pointed at the saved plugins."""
        if self.live:
            return None
        live, config = HOME / '.claude', folder / 'config'
        config.mkdir(mode=0o700)
        shutil.copy2(live / '.credentials.json', config)
        shutil.copy2(HOME / '.claude.json', config / '.claude.json')
        shutil.copytree(live / 'plugins', config / 'plugins', symlinks=True)
        for item in self.saved(live).iterdir():
            if item.name != 'projects':
                (shutil.copytree if item.is_dir() else shutil.copy2)(item, config / item.name)
        if (live / 'skills' / 'synced').is_dir():   # claude.ai's own skills: not in snapshots
            shutil.copytree(live / 'skills' / 'synced', config / 'skills' / 'synced', symlinks=True)
        marketplaces = config / 'plugins' / 'known_marketplaces.json'
        if marketplaces.is_file():
            marketplaces.write_text(self.relocate(marketplaces.read_text()))
        return config

    def relocate(self, text):
        """Points the live `ws` plugins at the saved ones."""
        plugins = WS_HOME / '.claude' / 'plugins'
        return text if self.live else text.replace(str(plugins), str(self.saved(plugins)))

    def cleanup(self):
        if self.root:
            shutil.rmtree(self.root, ignore_errors=True)


class Setup:
    def __init__(self, suite, conf):
        self.name = conf.stem
        self.conf = conf
        self.suite = suite
        get = lambda key: git_config(conf, 'setup.' + key)
        path = lambda v: suite / Path(os.path.expanduser(v))   # relative to the suite, or absolute, or ~/
        get_all = lambda key: [path(v) for v in git_config(conf, 'setup.' + key, all_values=True)]
        self.workspace = get('workspace')
        self.model = get('model')
        self.rules, self.claude_md, self.settings = get_all('rule'), get_all('claude-md'), get_all('settings')
        self.plugins, self.memory = get_all('plugin'), get_all('memory')
        self.output_style = path(get('output-style')) if get('output-style') else None
        self.remove = git_config(conf, 'setup.remove', all_values=True)
        self.user_files = [(path(src), dest) for src, dest in
                           (v.split() for v in git_config(conf, 'setup.user-file', all_values=True))]
        self.user_settings = get_all('user-settings')

    def apply_user(self, config):
        """Puts the setup's user-level files and settings into the session's Claude Code folder."""
        if (self.user_files or self.user_settings) and config is None:
            sys.exit(f'{self.conf}: user-file and user-settings need --reference (the live ~/.claude is not changed)')
        for src, dest in self.user_files:
            target = config / dest
            if target.is_dir() or target.is_symlink():
                shutil.rmtree(target) if target.is_dir() and not target.is_symlink() else target.unlink()
            target.parent.mkdir(parents=True, exist_ok=True)
            (shutil.copytree if src.is_dir() else shutil.copy2)(src, target)
        if self.user_settings:
            path = config / 'settings.json'
            settings = json.loads(path.read_text()) if path.is_file() else {}
            for extra in self.user_settings:
                settings = merge(settings, json.loads(extra.read_text()))
            path.write_text(json.dumps(settings, indent=2) + '\n')

    def build(self, root, base, state, config=None):
        """Copies the workspace at `root` below `base` in `state`, applies the setup, returns (copy, its project
        folder); `config` is the session's Claude Code folder when it is not the live one."""
        copy = base / root.relative_to(HOME)
        nested = [d.relative_to(root) for d in workspace_roots(root) if d != root]
        excludes = [f'--exclude={e}' for e in EXCLUDES] + [f'--exclude=/{n}' for n in nested]
        copy.mkdir(parents=True)
        rsync = ['rsync', '-a', *excludes]
        subprocess.run(rsync + [f'--max-size={MAX_FILE}', f'{root}/', f'{copy}/'], check=True)
        subprocess.run(rsync + ['-m', '--include=*/', '--include=.git/***', '--exclude=*', f'{root}/', f'{copy}/'],
                       check=True)
        large = subprocess.run(rsync + ['-n', '--exclude=.git', f'--min-size={MAX_FILE}', '--out-format=%n',
                                        f'{root}/', f'{copy}/'], capture_output=True, text=True, check=True)
        placeholders = [name for name in large.stdout.splitlines() if not name.endswith('/')]
        for name in placeholders:
            (copy / name).parent.mkdir(parents=True, exist_ok=True)
            (copy / name).touch()
        for name in EMPTY:
            if (root / name).is_dir():
                (copy / name).mkdir(exist_ok=True)
        # Worktrees name their repository by absolute path, and the repository its worktrees: point both at the copy.
        for link in [p for p in copy.rglob('.git') if p.is_file()] + list(copy.rglob('.git/worktrees/*/gitdir')):
            link.write_text(link.read_text().replace(str(root), str(copy)))
        hide_placeholders(copy, placeholders)
        if not state.live:   # what the snapshot holds replaces the live files, and the files it lacks go
            saved = state.saved(root)
            only = (['--exclude=/log'] if root == WS_HOME else
                    [f'--exclude=/{d}' for d in ('src', 'build', 'install', 'log', '.cache', 'worktrees', 'archived',
                                                 'packages', 'scratchpads', 'autoproj', '.autoproj')] + WORKSPACE_STATE)
            subprocess.run(['rsync', '-a', '--delete', *[f'--exclude={d}' for d in SKIP],
                            *[f'--exclude=/{n}' for n in nested], *only, f'{saved}/', f'{copy}/'], check=True)
        for parent in list(root.relative_to(HOME).parents)[:-1]:
            for name in ('CLAUDE.md', 'CLAUDE.local.md', '.claude/CLAUDE.md'):
                source = state.saved(HOME / parent / name)
                if source.is_file():
                    (base / parent / name).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(source, base / parent / name)
        for path in self.remove:
            target = copy / path
            shutil.rmtree(target) if target.is_dir() else target.unlink(missing_ok=True)
        (copy / '.claude' / 'rules').mkdir(parents=True, exist_ok=True)
        for rule in self.rules:
            shutil.copy2(rule, copy / '.claude' / 'rules' / rule.name)
        for extra in self.claude_md:
            with open(copy / 'CLAUDE.md', 'a') as out:
                out.write('\n' + extra.read_text())
        settings_path = copy / '.claude' / 'settings.json'
        settings = json.loads(settings_path.read_text()) if settings_path.is_file() else {}
        for extra in self.settings:
            settings = merge(settings, json.loads(extra.read_text()))
        if self.output_style:
            (copy / '.claude' / 'output-styles').mkdir(exist_ok=True)
            shutil.copy2(self.output_style, copy / '.claude' / 'output-styles' / self.output_style.name)
            match = re.search(r'^name:\s*(.+)$', self.output_style.read_text(), re.M)
            settings['outputStyle'] = match.group(1).strip() if match else self.output_style.stem
        settings_path.write_text(state.relocate(json.dumps(settings, indent=2)) + '\n')
        project = project_dir(copy, config)
        memory = project / 'memory'
        if state.saved(project_dir(root) / 'memory').is_dir():
            shutil.copytree(state.saved(project_dir(root) / 'memory'), memory)
        memory.mkdir(parents=True, exist_ok=True)
        for note in self.memory:
            shutil.copy2(note, memory / note.name)
            with open(memory / 'MEMORY.md', 'a') as index:
                index.write(f'- [{note.stem}]({note.name})\n')
        return copy, project


def loaded_files(setup, live_root, state):
    """The files a session of `setup` loads or may load (rules by path, skills when used), by group, as they are in
    `state`."""
    s = state.saved
    root, home = s(live_root), s(HOME)
    chain = [home / parent / 'CLAUDE.md' for parent in reversed(list(live_root.relative_to(HOME).parents)[:-1])]
    memory = s(project_dir(live_root) / 'memory')
    groups = {
        'CLAUDE.md chain': [p for p in chain + [root / 'CLAUDE.md'] if p.is_file()],
        'workspace rules and settings': sorted((root / '.claude' / 'rules').glob('*.md')) +
                                        [p for p in [root / '.claude' / 'settings.json'] if p.is_file()],
        'memory': sorted(memory.glob('*.md')) if memory.is_dir() else [],
        'user rules and settings': sorted((home / '.claude' / 'rules').glob('*.md')) +
                                   [p for p in [home / '.claude' / 'settings.json'] if p.is_file()],
        'skills': sorted(s(WS_HOME).glob('.claude/plugins/*/skills/*/SKILL.md')) +
                  sorted((home / '.claude' / 'skills').glob('*/skills/**/SKILL.md')),
        'setup additions': setup.rules + setup.claude_md + setup.settings + setup.memory + setup.user_settings +
                           [f for src, _ in setup.user_files for f in ([src] if src.is_file() else
                                                                       sorted(src.glob('**/*.md')))] +
                           ([setup.output_style] if setup.output_style else []) +
                           [p for d in setup.plugins for p in sorted(Path(d).glob('**/*.md'))],
    }
    return groups


SKIP = ['.git', 'node_modules', '__pycache__', '.venv', 'sandbox', 'results', 'out']
WORKSPACE_STATE = ['--include=*/', '--include=/.ws/**', '--include=/.claude/**', '--include=*.md',
                   '--include=*.code-workspace', '--exclude=*']


def instance_links():
    """The links below the top folders of ~/ws's [link] sections (`at = plans/<ws path>`...), relative to ~/ws."""
    config = WS_HOME / '.ws' / 'config'
    if not config.is_file():
        return []
    tops = {Path(value).parts[0] for options in sections(config, 'link').values()
            for option, value in options if option == 'at' and value and not Path(value).is_absolute()}
    found = []
    for top in sorted(tops - {'.', '..'}):
        if (WS_HOME / top).is_symlink():   # the whole folder a link: recorded, not followed
            found.append(Path(top))
            continue
        for folder, dirs, files in os.walk(WS_HOME / top):
            found += [Path(folder, n).relative_to(WS_HOME) for n in sorted(dirs + files)
                      if Path(folder, n).is_symlink()]
            dirs[:] = [d for d in dirs if d not in SKIP]   # the instance's own experiments: no .git, sandbox...
    return found


def rsync_literal(path):
    """`path` as an rsync pattern that matches itself only."""
    return re.sub(r'([\[\]*?\\])', r'\\\1', str(path))


def save_state(folder, known):
    """Copies the configuration and state of ~/ws and ~/.claude into `folder`, at their paths below the home folder:
    the tooling (CLI, scripts, plugins, templates, docs; not its reports' results or log/), each workspace's .ws/,
    .claude/ (rules, settings, handoffs, registry, workflows), markdown documents and VS Code workspace (not src/,
    build trees, scratchpads or archived/), the user-level rules, skills, output styles and settings (links followed),
    and the memory of every workspace. Files over 256 KiB are left out."""
    skip = [f'--exclude={d}' for d in SKIP]
    nested = [f'--exclude=/{r.relative_to(WS_HOME)}' for r in known.values() if r != WS_HOME]
    rsync = ['rsync', '-a', '-m', '--max-size=256k']
    target = folder / WS_HOME.relative_to(HOME)
    target.mkdir(parents=True)
    # -L: the tooling's folders may be links into a package (bin, lib, scripts, .claude/plugins): store what they
    # hold, so the archive stands alone; links.txt records them. The instance's links to the workspaces' documents
    # (its [link] sections: plans/<ws path>, scratchpads/..., experiments/<ws>.<report>) are recorded, not followed
    instance = instance_links()
    subprocess.run(rsync + ['-L'] + skip + nested + [f'--exclude=/{rsync_literal(p)}' for p in instance] +
                   ['--exclude=/log', f'{WS_HOME}/', f'{target}/'], check=True)
    links = [f'{p.name} -> {os.readlink(p)}' for p in sorted(WS_HOME.iterdir()) if p.is_symlink()] + \
        [f'.claude/{p.name} -> {os.readlink(p)}' for p in sorted((WS_HOME / '.claude').iterdir()) if p.is_symlink()] + \
        [f'{p} -> {os.readlink(WS_HOME / p)}' for p in instance]
    if links:
        (target / 'links.txt').write_text('\n'.join(links) + '\n')
    workspace_dirs = [f'--exclude=/{d}' for d in ('src', 'build', 'install', 'log', '.cache', 'worktrees', 'archived',
                                                    'packages', 'scratchpads', 'autoproj', '.autoproj')]
    for root in known.values():
        if root != WS_HOME:
            (folder / root.relative_to(HOME)).mkdir(parents=True, exist_ok=True)
            subprocess.run(rsync + skip + workspace_dirs + WORKSPACE_STATE +
                           [f'{root}/', f'{folder / root.relative_to(HOME)}/'], check=True)
    for name in ('rules', 'skills', 'output-styles', 'agents', 'settings.json', 'CLAUDE.md'):
        if (HOME / '.claude' / name).exists():
            (folder / '.claude').mkdir(exist_ok=True)
            subprocess.run(rsync + ['-L', '--exclude=/skills/synced'] + skip +   # synced: claude.ai's own skills
                           [str(HOME / '.claude' / name), f'{folder / ".claude"}/'],
                           check=True)
    for root in known.values():
        memory = project_dir(root) / 'memory'
        if memory.is_dir():
            shutil.copytree(memory, folder / memory.relative_to(HOME))


def snapshot(out, setups, known, state, note=''):
    """Writes out/context.md: what the sessions of this run loaded, so a result can be tied to its context."""
    import hashlib
    version = subprocess.run(['claude', '--version'], capture_output=True, text=True).stdout.strip()
    lines = [f'# Context of the run {out.name}', '',
             f'Claude Code {version}; written {datetime.datetime.now():%Y-%m-%d %H:%M}. {note}'.rstrip(), '',
             'Each file a session of the setup loads at start, or later (path-scoped rules, skills when used), with '
             'the first 12 hex digits of its sha256 and its line count. Compare two runs\' files to see what changed.']
    repos = {}
    for setup in setups:
        lines += ['', f'## {setup.name}', '', '| File | sha256 | Lines |', '| --- | --- | --- |']
        for group, files in loaded_files(setup, known[setup.workspace], state).items():
            for path in files:
                data = path.read_bytes()
                home = next((h for h in (state.saved(HOME), HOME) if path.is_relative_to(h)), None)
                shown = f'~/{path.relative_to(home)}' if home else str(path)
                lines.append(f'| `{shown}` ({group}) | `{hashlib.sha256(data).hexdigest()[:12]}` | '
                             f'{data.count(b"\n")} |')
                top = subprocess.run(['git', '-C', str(path.resolve().parent), 'rev-parse', '--show-toplevel'],
                                     capture_output=True, text=True).stdout.strip() if state.live else ''
                if top and top not in repos:
                    head = subprocess.run(['git', '-C', top, 'log', '-1', '--format=%h %cs'], capture_output=True,
                                          text=True).stdout.strip()
                    dirty = subprocess.run(['git', '-C', top, 'status', '--porcelain'], capture_output=True,
                                           text=True).stdout.strip()
                    repos[top] = f'{head}{", uncommitted changes" if dirty else ""}'
    if repos:
        lines += ['', '## Repositories', '', 'Loaded files that live in a git repository (through links, for the '
                  'user-level ones):', '', '| Repository | Head |', '| --- | --- |']
        lines += [f'| `{top.replace(str(HOME), "~", 1)}` | {head} |' for top, head in sorted(repos.items())]
    if state.live:
        archive = save_snapshot(out.name, known)
        shown = str(archive).replace(str(HOME), '~', 1)
        lines += ['', f'A copy of the configuration and state of `~/ws` and `~/.claude` at that time, at their paths '
                  f'below the home folder: `{shown}` (`tar -xzf {shown} -C <folder>`).']
    else:
        lines += ['', f'The sessions ran in the state saved in `{SNAPSHOTS.name}/{state.name}` (`--reference`), so the '
                  'files above are as they are in it.']
    (out / 'context.md').write_text('\n'.join(lines) + '\n')


def save_snapshot(stamp, known):
    """Saves the state as SNAPSHOTS/<stamp>.tar.gz and keeps SNAPSHOTS/current pointing at the live ~/ws."""
    SNAPSHOTS.mkdir(parents=True, exist_ok=True)
    current = SNAPSHOTS / 'current'
    if not current.is_symlink():
        current.symlink_to(WS_HOME)
    archive = SNAPSHOTS / f'{stamp}.tar.gz'
    with tempfile.TemporaryDirectory() as folder:
        save_state(Path(folder), known)
        subprocess.run(['tar', '-czf', str(archive), '-C', folder, '.'], check=True)
    return archive


def merge(base, extra):
    out = dict(base)
    for key, value in extra.items():
        out[key] = merge(out[key], value) if isinstance(value, dict) and isinstance(out.get(key), dict) else value
    return out


class Case:
    def __init__(self, folder):
        self.name = folder.name
        self.prompt = (folder / 'prompt.md').read_text().strip()
        conf = folder / 'case.conf'
        self.setups = (git_config(conf, 'case.setups') or '*').split()
        self.runs = int(git_config(conf, 'case.runs') or 3)
        self.max_turns = int(git_config(conf, 'case.max-turns') or 20)
        self.tools = git_config(conf, 'case.tools')
        self.document = git_config(conf, 'case.document')
        if self.document and (Path(self.document).is_absolute() or '..' in Path(self.document).parts):
            sys.exit(f'{conf}: document = {self.document}: give a path inside the workspace copy')
        self.checks = {name: options[0] for name, options in sections(conf, 'check').items()}

    def applies(self, setup):
        return any(fnmatch.fnmatch(setup.name, glob) for glob in self.setups)


def read_stream(path):
    info = {'start_tokens': None, 'tools': [], 'skills': [], 'reply': '', 'usage': {}, 'cost_usd': 0.0, 'turns': 0,
            'denials': [], 'five_hour': None, 'seven_day': None, 'loaded_skills': 0, 'output_style': None,
            'error': None}
    for line in open(transcript_path(path), errors='ignore'):
        try:
            event = json.loads(line)
        except ValueError:
            continue
        kind = event.get('type')
        if kind == 'system' and event.get('subtype') == 'init':
            info['loaded_skills'] = len(event.get('skills') or [])
            info['output_style'] = event.get('output_style')
        elif kind == 'assistant':
            message = event.get('message', {})
            usage = message.get('usage') or {}
            if info['start_tokens'] is None and usage:
                info['start_tokens'] = sum(usage.get(k) or 0 for k in
                                           ('input_tokens', 'cache_creation_input_tokens', 'cache_read_input_tokens'))
            for block in message.get('content') or []:
                if block.get('type') == 'tool_use':
                    info['tools'].append(f"{block.get('name')} {json.dumps(block.get('input'), ensure_ascii=False)}")
                    if block.get('name') == 'Skill':
                        info['skills'].append((block.get('input') or {}).get('skill'))
        elif kind == 'rate_limit_event':
            windows = (event.get('rate_limit_info') or {}).get('unifiedWindows') or {}
            info['five_hour'] = (windows.get('five_hour') or {}).get('utilization', info['five_hour'])
            info['seven_day'] = (windows.get('seven_day') or {}).get('utilization', info['seven_day'])
        elif kind == 'result':
            info['reply'] = event.get('result') or ''
            info['usage'] = {k: v for k, v in (event.get('usage') or {}).items() if isinstance(v, int)}
            info['cost_usd'] = event.get('total_cost_usd') or 0.0
            info['turns'] = event.get('num_turns') or 0
            info['denials'] = [f"{d.get('tool_name')} {json.dumps(d.get('tool_input'), ensure_ascii=False)}"
                               for d in event.get('permission_denials') or []]
            if event.get('is_error'):
                info['error'] = event.get('subtype')
    return info


JUDGE_MODEL = 'sonnet'   # steadier than haiku on the same text: retest spread 0.31 against 0.48 points of 5
JUDGE_VOTES = 1          # calls per document; each check keeps the median of its answers
JUDGE_SYSTEM = 'You grade texts. Answer exactly as asked.'   # Claude Code's own prompt is not needed to grade
JUDGE_CALL_USD = 0.0075  # a Sonnet call grading one document, until the ledger has measured ones
SESSION_FLOOR = {'out': 8000, 'in': 200000}   # the per-session kill limits never go below these tokens


def ask_judge(prompt):
    """One judge call; returns its answer, its API-equivalent cost and its cache-write tokens."""
    done = subprocess.run(['claude', '-p', '--model', JUDGE_MODEL, '--no-session-persistence', '--tools', '',
                           '--setting-sources', '', '--system-prompt', JUDGE_SYSTEM, '--output-format', 'json',
                           '--', prompt], capture_output=True, text=True, stdin=subprocess.DEVNULL,
                          cwd=tempfile.gettempdir(), env=child_env(), timeout=300)
    try:
        reply = json.loads(done.stdout)
    except ValueError:
        return '', 0.0, 0
    return ((reply.get('result') or '').strip(), reply.get('total_cost_usd', 0),
            (reply.get('usage') or {}).get('cache_creation_input_tokens', 0))


def model_checks(case):
    return [(name, kind, question) for name, (kind, question) in case.checks.items() if kind in ('judge', 'rate')]


def ask_model_checks(checks, text):
    """All the judge and rate checks of one document in one call per vote; the median answer of each, as a score
    (yes 1, no 0; a rating 1 to 5 as 0 to 1), the cost, the calls and their cache writes."""
    lines = '\n'.join(f'- {name} ({"yes or no" if kind == "judge" else "1 (not at all) to 5 (fully)"}): {question}'
                      for name, kind, question in checks)
    prompt = (f'Grade the text below on each question. Answer with one line per question, "<name>: <answer>", '
              f'nothing else.\n{lines}\n<text>\n{text}\n</text>')
    answers, cost, writes = {name: [] for name, _, _ in checks}, 0.0, 0
    for _ in range(JUDGE_VOTES):
        reply, spent, cache_writes = ask_judge(prompt)
        cost, writes = cost + spent, writes + cache_writes
        for name, kind, _ in checks:
            found = re.search(rf'^[\s*-]*{re.escape(name)}\s*:\s*\**\s*(yes|no|[1-5])', reply, re.I | re.M)
            if found:
                word = found.group(1).lower()
                answers[name].append(word == 'yes' if kind == 'judge' else (int(word) - 1) / 4)
    median = lambda values: sorted(values)[len(values) // 2] if values else None
    return {name: median(values) for name, values in answers.items()}, cost, JUDGE_VOTES, writes


def grade(case, info):
    """The checks of one session: (results, score, judge cost, judge calls, judge cache writes)."""
    results = {}
    for name, (kind, value) in case.checks.items():
        if kind in ('reply', 'reply-not'):
            hit = re.search(value, info['reply'], re.I | re.M) is not None
            results[name] = hit == (kind == 'reply')
        elif kind in ('tool', 'tool-not'):
            hit = any(re.search(value, call, re.I) for call in info['tools'])
            results[name] = hit == (kind == 'tool')
        elif kind == 'skill':
            results[name] = value in info['skills']
        elif kind not in ('judge', 'rate'):
            results[name] = None
    cost = calls = writes = 0
    if (checks := model_checks(case)):
        answers, cost, calls, writes = ask_model_checks(checks, info['reply'])
        results.update(answers)
    results = {name: results.get(name) for name in case.checks}   # the suite's order
    scored = [v for v in results.values() if v is not None]
    return results, (sum(scored) / len(scored) if scored else None), cost, calls, writes


def grade_all(out, jobs):
    """Grades every session of a results folder, `jobs` at a time, after the sessions: a judge call never holds a
    session slot. Rewrites results.jsonl and summary.md; returns the judges' cost, calls and cache writes."""
    suite = suite_of(out)
    records = [json.loads(line) for line in open(out / 'results.jsonl')]
    cases = {name: Case(suite / 'cases' / name) for name in {r['case'] for r in records}}
    lock, totals = threading.Lock(), [0.0, 0, 0]

    def one(record):
        folder = out / 'runs' / record['setup'] / record['case'] / str(record['run'])
        info = read_stream(folder / 'stream.jsonl')
        case = cases[record['case']]
        if case.document and not (folder / 'document.md').is_file():   # nothing written: every check fails
            record['document'] = 'missing'
            record['checks'], record['score'], cost, calls, writes = {name: False for name in case.checks}, 0.0, 0, 0, 0
        else:
            if case.document:   # the written file is graded, not the reply
                info['reply'] = (folder / 'document.md').read_text(errors='replace')
                record.pop('document', None)
            record['checks'], record['score'], cost, calls, writes = grade(case, info)
        record['judge_cost_usd'], record['judge_calls'] = round(cost, 4), calls
        with lock:
            totals[0] += cost
            totals[1] += calls
            totals[2] += writes
            print(f"graded {record['setup']:24} {record['case']:24} #{record['run']}  score {fmt(record['score'])}",
                  flush=True)

    with concurrent.futures.ThreadPoolExecutor(max_workers=max(jobs, 1)) as pool:
        for future in [pool.submit(one, r) for r in records]:
            future.result()
    (out / 'results.jsonl').write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in records))
    (out / 'summary.md').write_text(summary(out))
    return tuple(totals)


def plan_usage():
    """The plan's 5-hour and 7-day utilization now (0 to 1), from one tiny haiku call; None when not reported."""
    done = subprocess.run(['claude', '-p', '--model', 'haiku', '--no-session-persistence', '--tools', '',
                           '--output-format', 'stream-json', '--verbose', '--', 'ok'], capture_output=True, text=True,
                          cwd=tempfile.gettempdir(), env=child_env(), timeout=120)
    five = week = None
    for line in done.stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get('type') == 'rate_limit_event':
            windows = (event.get('rate_limit_info') or {}).get('unifiedWindows') or {}
            five = (windows.get('five_hour') or {}).get('utilization', five)
            week = (windows.get('seven_day') or {}).get('utilization', week)
    return five, week


def ledger():
    return [json.loads(line) for line in open(LEDGER)] if LEDGER.is_file() else []


def append_ledger(entry):
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    with open(LEDGER, 'a') as out:
        out.write(json.dumps(entry) + '\n')


def mean_score(out):
    scores = [r['score'] for r in map(json.loads, open(out / 'results.jsonl')) if r['score'] is not None]
    return round(sum(scores) / len(scores), 3) if scores else None


def record_run(out, suite, state, before, after, planned, args, stopped, judges):
    """Appends the run to the ledger: what its sessions and judges cost, what it scored, the plan's usage around it."""
    rows = [json.loads(line) for line in open(out / 'results.jsonl')] if (out / 'results.jsonl').is_file() else []
    append_ledger({'kind': 'run', 'stamp': out.name, 'suite': suite.name, 'results': stored(out),
                   'reference': state.name, 'sessions': len(rows), 'planned': planned, 'jobs': args.jobs,
                   'models': sorted({r['model'] for r in rows}),
                   'cost_usd': round(sum(r['cost_usd'] for r in rows), 2),
                   'judge_usd': round(judges[0], 2), 'judge_calls': judges[1], 'judge_cache_writes': judges[2],
                   'judge_model': JUDGE_MODEL, 'judge_votes': JUDGE_VOTES,
                   'input_tokens': sum(r['input_tokens'] for r in rows),
                   'output_tokens': sum(r['output_tokens'] for r in rows), 'mean_score': mean_score(out),
                   'five_hour': [before[0], after[0]], 'seven_day': [before[1], after[1]], 'before_measured': True,
                   'stopped': stopped})


def record_regrade(out, before, after, judges):
    """Appends a regrade (judge calls only) to the ledger, and keeps the run's own line on its latest grading."""
    entries = ledger()
    for entry in entries:
        if resolved(entry['results']).resolve() == out.resolve() and entry.get('kind', 'run') == 'run':
            entry['mean_score'], entry['graded_by'] = mean_score(out), JUDGE_MODEL
    if entries:
        LEDGER.write_text(''.join(json.dumps(e) + '\n' for e in entries))
    append_ledger({'kind': 'regrade', 'stamp': datetime.datetime.now().strftime('%Y-%m-%dT%H-%M-%S'),
                   'suite': suite_of(out).name, 'results': stored(out), 'cost_usd': 0.0,
                   'judge_usd': round(judges[0], 2), 'judge_calls': judges[1], 'judge_cache_writes': judges[2],
                   'judge_model': JUDGE_MODEL, 'judge_votes': JUDGE_VOTES, 'mean_score': mean_score(out),
                   'five_hour': [before[0], after[0]], 'seven_day': [before[1], after[1]], 'before_measured': True})


def total_usd(entry):
    return entry['cost_usd'] + entry.get('judge_usd', 0)   # backfilled lines hold the judges in cost_usd


KEYS = ('usd', 'out', 'in')   # what a session is expected to cost: USD, output tokens, input tokens (cache included)


def history(suite):
    """Past sessions from the ledger's runs: {'pair': {(setup, case): [rows]}, 'case': {case: [rows]}, 'suite': [rows]}
    for this suite and 'all': [rows] for every suite, each row a dict of KEYS. Sessions stopped early (killed by a
    guard, or timed out: their cost is estimated) are left out: they did not finish."""
    found = {'pair': {}, 'case': {}, 'suite': [], 'all': []}
    for entry in ledger():
        results = resolved(entry['results']) / 'results.jsonl'
        if entry.get('kind', 'run') != 'run' or not results.is_file():
            continue
        for row in map(json.loads, open(results)):
            if row.get('cost_estimated') or str(row.get('error') or '').startswith('killed') \
                    or not row.get('cost_usd'):
                continue
            item = {'usd': row['cost_usd'], 'out': row.get('output_tokens') or 0, 'in': row.get('input_tokens') or 0}
            if entry['suite'] == suite.name:
                found['pair'].setdefault((row['setup'], row['case']), []).append(item)
                found['case'].setdefault(row['case'], []).append(item)
                found['suite'].append(item)
            found['all'].append(item)
    return found


def expectations(plan, suite):
    """What each planned session should cost, by KEYS, and where the figure comes from: the same setup and case;
    else the setup's ratio to the other setups on the cases it ran, times this case (a setup that writes twice as
    much elsewhere is expected to here too); else the case; else the suite; else every past session."""
    past = history(suite)
    mean = lambda rows, key: sum(r[key] for r in rows) / len(rows)
    expected = {}
    for setup, case, _ in plan:
        if (setup.name, case.name) in expected:
            continue
        pair, on_case = past['pair'].get((setup.name, case.name)), past['case'].get(case.name)
        mine = [(c, rows) for (s, c), rows in past['pair'].items() if s == setup.name]
        if pair:
            guess, source = {k: mean(pair, k) for k in KEYS}, 'setup and case'
        elif mine and on_case:
            ratio = {}
            for k in KEYS:   # cases without the measure (old rows have no tokens) do not count
                ratios = [mean(rows, k) / mean(past['case'][c], k) for c, rows in mine if mean(past['case'][c], k)]
                ratio[k] = sum(ratios) / len(ratios) if ratios else 1.0
            guess, source = {k: ratio[k] * mean(on_case, k) for k in KEYS}, 'setup times case'
        elif on_case:
            guess, source = {k: mean(on_case, k) for k in KEYS}, 'case'
        elif past['suite'] or past['all']:
            rows = past['suite'] or past['all']
            guess, source = {k: mean(rows, k) for k in KEYS}, 'suite' if past['suite'] else 'all suites'
        else:
            guess, source = None, 'nothing'
        expected[(setup.name, case.name)] = (guess, source)
    return expected


def token_price():
    """USD per output token and per input token (cache included), fitted by least squares on the ledger's sessions:
    a rough price (median error about 30% on 215 sessions, 2026-10-13), enough for a guard several times above it."""
    rows = history(Path('-'))['all']
    so, si = sum(r['out'] ** 2 for r in rows), sum(r['in'] ** 2 for r in rows)
    soi = sum(r['out'] * r['in'] for r in rows)
    det = so * si - soi * soi
    if len(rows) < 20 or det <= 0:
        return 6e-5, 2.5e-7   # the fit of 2026-10-13
    a = (sum(r['out'] * r['usd'] for r in rows) * si - sum(r['in'] * r['usd'] for r in rows) * soi) / det
    b = (so * sum(r['in'] * r['usd'] for r in rows) - soi * sum(r['out'] * r['usd'] for r in rows)) / det
    return max(a, 0.0), max(b, 0.0)


def estimate(plan, suite, expected=None):
    """The expected cost of a plan: each session from expectations(), its judges from the measured cost per judge
    call; and the plan points it should take, as the range of points per USD the ledger's runs and regrades
    measured."""
    entries = ledger()
    expected = expected or expectations(plan, suite)
    sessions, sources = 0.0, {}
    for setup, case, _ in plan:
        guess, source = expected[(setup.name, case.name)]
        sessions += guess['usd'] if guess else 0.0
        sources[source] = sources.get(source, 0) + 1
    mean = lambda values: sum(values) / len(values)
    measured = [e['judge_usd'] / e['judge_calls'] for e in entries
                if e.get('judge_calls') and e.get('judge_model') == JUDGE_MODEL]
    per_call = mean(measured) if measured else JUDGE_CALL_USD
    judges = per_call * JUDGE_VOTES * sum(1 for _, case, _ in plan if model_checks(case))

    def per_usd(window):
        ratios = [100 * (e[window][1] - e[window][0]) / total_usd(e) for e in entries
                  if total_usd(e) > 0.5 and None not in e[window]]   # below 0.5 USD the 1-point steps dominate
        return (min(ratios), max(ratios)) if ratios else None
    return sessions, judges, per_usd('five_hour'), per_usd('seven_day'), sources, len(entries)


def print_estimate(plan, suite, args, expected=None):
    sessions, judges, five, week, sources, runs = estimate(plan, suite, expected)
    now = plan_usage()
    usd = sessions + judges
    basis = ', '.join(f'{n} from {k}' for k, n in sources.items())
    print(f'estimate: {usd:.1f} USD API-equivalent: sessions {sessions:.1f} ({basis}), judges {judges:.1f} '
          f'({JUDGE_MODEL}, {JUDGE_VOTES} vote(s)); {runs} lines in {LEDGER.name}')
    if five is not None:
        low5, high5 = usd * five[0], usd * five[1]
        low7, high7 = (usd * week[0], usd * week[1]) if week else (0, 0)
        print(f'          +{low5:.0f} to +{high5:.0f} points of the 5-hour window (now {fmt_pct(now[0])}), '
              f'+{low7:.1f} to +{high7:.1f} of the 7-day one (now {fmt_pct(now[1])}); the windows also count the '
              f'user\'s other sessions')
        if high5 >= args.max_usage:
            print(f'          up to --max-usage {args.max_usage:.0f} or past it: the run may stop early')
        if now[0] is not None and 100 * now[0] + high5 >= args.max_window:
            print(f'          may pass --max-window {args.max_window:.0f}%')
        if args.max_weekly is not None and high7 >= args.max_weekly:
            print(f'          up to --max-weekly {args.max_weekly:.0f} or past it: the run may stop early')
    return now


def fmt_pct(value):
    return '?' if value is None else f'{100 * value:.0f}%'


def watch_session(command, cwd, env, stream_path, stderr_path, timeout, limits):
    """Runs one session, writing its event stream as it comes, and kills it the moment it passes a limit: `limits`
    holds 'out' and 'in' (tokens: output, and input with the cache) and 'usd' (by token_price()), each None when not
    set. The command must ask for --include-partial-messages: the assistant events hold only the first few output
    tokens of a message, its message_delta holds them all. Tokens are those of the main session, as in the result
    event and the ledger; a subagent's are not streamed. The partial events are not written to the stream file.
    Returns (reason, totals): reason is 'timeout', 'killed: <what>' or None."""
    price_out, price_in = limits.get('price') or (0.0, 0.0)
    usage, current, reason = {}, None, None
    with open(stream_path, 'w') as stream, open(stderr_path, 'w') as errors:
        proc = subprocess.Popen(command, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=errors, text=True,
                                start_new_session=True)   # its own process group: a kill reaches its tools too

        def stop(sig):
            with contextlib.suppress(ProcessLookupError):   # it may end between the poll and the kill
                if proc.poll() is None:
                    os.killpg(proc.pid, sig)

        timer = threading.Timer(timeout, stop, (signal.SIGKILL,))
        timer.start()
        try:
            for line in proc.stdout:
                if not line.startswith('{"type":"stream_event"'):
                    stream.write(line)
                if reason or ('"message_start"' not in line and '"message_delta"' not in line):
                    continue
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                inner = event.get('event') or {}
                if event.get('type') != 'stream_event' or event.get('parent_tool_use_id'):
                    continue
                if inner.get('type') == 'message_start':
                    current = (inner.get('message') or {}).get('id') or len(usage)
                    u = (inner.get('message') or {}).get('usage') or {}
                elif inner.get('type') == 'message_delta':
                    u = inner.get('usage') or {}
                else:
                    continue
                usage[current] = (
                    u.get('output_tokens') or 0,
                    sum(u.get(k) or 0 for k in ('input_tokens', 'cache_creation_input_tokens', 'cache_read_input_tokens')))
                out = sum(o for o, _ in usage.values())
                inp = sum(i for _, i in usage.values())
                usd = out * price_out + inp * price_in
                for key, value, unit in (('out', out, 'output tokens'), ('in', inp, 'input tokens'),
                                         ('usd', usd, 'USD (estimated)')):
                    if limits.get(key) is not None and value > limits[key]:
                        reason = f'killed: {value:,.2f} {unit}, over the limit of {limits[key]:,.2f}' if key == 'usd' \
                            else f'killed: {value:,} {unit}, over the limit of {limits[key]:,.0f}'
                        break
                if reason:
                    stream.flush()
                    stop(signal.SIGTERM)
                    try:
                        proc.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        stop(signal.SIGKILL)
            proc.wait()
        finally:
            timed_out = not timer.is_alive() and proc.returncode not in (0, None) and not reason
            timer.cancel()
    totals = {'out': sum(o for o, _ in usage.values()), 'in': sum(i for _, i in usage.values())}
    totals['usd'] = totals['out'] * price_out + totals['in'] * price_in
    return (reason or ('timeout' if timed_out else None)), totals


class Runner:
    def __init__(self, args, suite, out, state, expected=None):
        self.args, self.suite, self.out, self.state = args, suite, out, state
        self.expected = expected or {}
        self.price = token_price()
        self.lock = threading.Lock()
        self.start_usage = self.last_usage = None
        self.start_week = self.last_week = None
        self.cost = 0.0
        self.expected_done = 0.0   # what the finished sessions were expected to cost, for --max-overrun
        self.done = 0
        self.stopped = None

    def limits(self, setup, case):
        """The kill limits of one session: --session-factor times what it is expected to use, never below the
        floors (a short session's spread would kill it otherwise), and --session-max-usd. A measure the past
        sessions did not record (old rows have no tokens) gets no limit."""
        guess, _ = self.expected.get((setup.name, case.name), (None, None))
        factor = self.args.session_factor
        limits = {'out': None, 'in': None, 'usd': self.args.session_max_usd, 'price': self.price}
        for key in ('out', 'in'):
            if guess and factor and guess[key]:
                limits[key] = max(factor * guess[key], SESSION_FLOOR[key])
        return limits

    def over_budget(self):
        with self.lock:
            if self.stopped:
                return True
            if self.args.max_cost is not None and self.cost >= self.args.max_cost:
                self.stopped = f'API-equivalent cost reached {self.cost:.2f} USD'
            elif self.last_usage is not None and self.start_usage is not None:
                if self.last_usage - self.start_usage >= self.args.max_usage / 100:
                    self.stopped = f'the 5-hour window rose {100 * (self.last_usage - self.start_usage):.0f} points'
                elif self.last_usage >= self.args.max_window / 100:
                    self.stopped = f'the 5-hour window reached {100 * self.last_usage:.0f}%'
            if not self.stopped and self.last_week is not None and self.args.max_weekly is not None:
                if self.last_week - self.start_week >= self.args.max_weekly / 100:
                    self.stopped = f'the 7-day window rose {100 * (self.last_week - self.start_week):.0f} points'
            if not self.stopped and self.args.max_overrun and self.done >= self.args.overrun_after \
                    and self.expected_done > 0 and self.cost > self.args.max_overrun * self.expected_done:
                self.stopped = (f'the {self.done} sessions so far cost {self.cost:.2f} USD, '
                                f'{self.cost / self.expected_done:.1f} times the {self.expected_done:.2f} expected '
                                f'(--max-overrun {self.args.max_overrun:g}); estimate again with --dry-run, which now '
                                f'knows them')
            return bool(self.stopped)

    def run(self, setup, root, case, number):
        if self.over_budget():
            return None
        folder = self.out / 'runs' / setup.name / case.name / str(number)
        folder.mkdir(parents=True)
        base = Path(tempfile.mkdtemp(prefix='session-eval.'))
        config = self.state.config(base)
        setup.apply_user(config)
        copy, project = setup.build(root, base, self.state, config)
        session = str(uuid.uuid4())
        command = ['claude', '-p', '--session-id', session, '--output-format', 'stream-json', '--verbose',
                   '--include-partial-messages', '--max-turns', str(case.max_turns),
                   '--settings', str(copy / '.claude' / 'settings.json')]
        model = self.args.model or setup.model
        command += ['--model', model] if model else []
        command += ['--tools', case.tools] if case.tools is not None else []
        for plugin in setup.plugins:
            command += ['--plugin-dir', str(plugin)]
        started = datetime.datetime.now()
        env = child_env() | ({'CLAUDE_CONFIG_DIR': str(config)} if config else {})
        guard, totals = watch_session(command + ['--', case.prompt], copy, env, folder / 'stream.jsonl',
                                      folder / 'stderr.txt', self.args.timeout, self.limits(setup, case))
        seconds = (datetime.datetime.now() - started).total_seconds()
        info = read_stream(folder / 'stream.jsonl')
        estimated = guard and not info['cost_usd']   # no result event: the cost is estimated from the tokens seen
        if estimated:
            info['cost_usd'] = totals['usd']
            info['usage'] = {'output_tokens': totals['out'], 'input_tokens': totals['in']}
        (folder / 'reply.txt').write_text(info['reply'] + '\n')
        store_transcript(folder / 'stream.jsonl', self.out.parent)
        if case.document and (copy / case.document).is_file():
            shutil.copy2(copy / case.document, folder / 'document.md')
        record = {'setup': setup.name, 'case': case.name, 'run': number, 'reference': self.state.name,
                  'model': model or 'default',
                  'score': None, 'checks': {}, 'start_tokens': info['start_tokens'],   # graded after all sessions
                  'input_tokens': sum(info['usage'].get(k, 0) for k in
                                      ('input_tokens', 'cache_creation_input_tokens', 'cache_read_input_tokens')),
                  'output_tokens': info['usage'].get('output_tokens', 0), 'cost_usd': round(info['cost_usd'], 4),
                  'judge_cost_usd': 0.0, 'judge_calls': 0, 'turns': info['turns'], 'seconds': round(seconds),
                  'five_hour': info['five_hour'], 'seven_day': info['seven_day'],
                  'loaded_skills': info['loaded_skills'], 'output_style': info['output_style'],
                  'skills': info['skills'], 'denials': info['denials'],
                  'error': guard or info['error']}
        if estimated:
            record['cost_estimated'] = True
        with self.lock:
            self.cost += info['cost_usd']
            guess, _ = self.expected.get((setup.name, case.name), (None, None))
            self.expected_done += guess['usd'] if guess else info['cost_usd']
            self.done += 1
            if info['five_hour'] is not None:
                self.start_usage = info['five_hour'] if self.start_usage is None else self.start_usage
                self.last_usage = info['five_hour']
            if info['seven_day'] is not None:
                self.start_week = info['seven_day'] if self.start_week is None else self.start_week
                self.last_week = info['seven_day']
            with open(self.out / 'results.jsonl', 'a') as results:
                results.write(json.dumps(record, ensure_ascii=False) + '\n')
            print(f"{setup.name:24} {case.name:24} #{number}  start {info['start_tokens']}  "
                  f"out {record['output_tokens']}  5h {fmt(info['five_hour'])}"
                  + (f"  {guard}" if guard else ''), flush=True)
        if self.args.keep:
            (folder / 'copy.txt').write_text(f'{copy}\n{project}\n')
        else:
            shutil.rmtree(base, ignore_errors=True)
            shutil.rmtree(project, ignore_errors=True)
        return record


def suite_of(out):
    """The suite a results folder was made from."""
    run = out / 'run.json'
    if not run.is_file():
        return out.parent.parent
    suite = Path(json.loads(run.read_text())['suite'])
    return suite if suite.is_dir() or not SUITES else SUITES / suite.name   # a suite moved since: $EVAL_SUITES


def regrade(out, jobs):
    """Grades a results folder again with the suite's current checks, and records the judges' usage."""
    before = plan_usage()
    judges = grade_all(out, jobs)
    record_regrade(out, before, plan_usage(), judges)
    print(f'judges: {judges[1]} calls, {judges[0]:.2f} USD API-equivalent')


def fmt(value):
    return '-' if value is None else f'{value:.2f}' if isinstance(value, float) else str(value)


def summary(out):
    records = [json.loads(line) for line in open(out / 'results.jsonl')] if (out / 'results.jsonl').is_file() else []
    groups = {}
    for record in records:
        groups.setdefault((record['setup'], record['case']), []).append(record)
    mean = lambda values: sum(values) / len(values) if values else None
    lines = ['| Setup | Case | Runs | Score | Tokens at start | Tokens in | Tokens out | API-equivalent USD |'
             ' Skills invoked |', '| --- | --- | --- | --- | --- | --- | --- | --- | --- |']
    for (setup, case), runs in sorted(groups.items()):
        scores = [r['score'] for r in runs if r['score'] is not None]
        skills = sorted({s for r in runs for s in r['skills'] if s})
        lines.append(f"| {setup} | {case} | {len(runs)} | {fmt(mean(scores))} | "
                     f"{fmt(round(mean([r['start_tokens'] or 0 for r in runs])))} | "
                     f"{fmt(round(mean([r['input_tokens'] for r in runs])))} | "
                     f"{fmt(round(mean([r['output_tokens'] for r in runs])))} | "
                     f"{fmt(round(sum(r['cost_usd'] + r['judge_cost_usd'] for r in runs), 2))} | "
                     f"{', '.join(skills) or 'none'} |")
    usage = [r['five_hour'] for r in records if r['five_hour'] is not None]
    if usage:
        week = [r['seven_day'] for r in records if r['seven_day'] is not None]
        lines.append(f'\nPlan usage after the first run and after the last: 5-hour window {100 * usage[0]:.0f}% and '
                     f'{100 * usage[-1]:.0f}%, 7-day window {100 * week[0]:.0f}% and {100 * week[-1]:.0f}%.')
    return '\n'.join(lines) + '\n'


def main():
    global JUDGE_MODEL, JUDGE_VOTES
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('suite', type=Path, help='suite folder, or with --summary a results folder')
    parser.add_argument('--summary', action='store_true', help='print the summary of a results folder and exit')
    parser.add_argument('--snapshot', action='store_true',
                        help='write context.md and the snapshot for a results folder made before runs did it')
    parser.add_argument('--regrade', action='store_true',
                        help='grade the runs of a results folder again with the current checks, rewrite its results')
    parser.add_argument('--reference', default=SNAPSHOTS / 'current',
                        help='the state the sessions run in: a snapshot archive, or the live ~/ws (default '
                             '~/snapshot/ws/current)')
    parser.add_argument('--out', type=Path, help='where the results folders go (default: SUITE_DIR/results)')
    parser.add_argument('--setup', action='append', default=[], help='only setups matching this glob (repeatable)')
    parser.add_argument('--case', action='append', default=[], help='only cases matching this glob (repeatable)')
    parser.add_argument('--runs', type=int, help='runs per setup and case (default: the case\'s runs)')
    parser.add_argument('--model', help='model for every setup (default: the setup\'s, else Claude Code\'s)')
    parser.add_argument('-j', '--jobs', type=int, default=1, help='sessions at once (default 1)')
    parser.add_argument('--judge-model', default=JUDGE_MODEL,
                        help=f'model of the judge and rate checks (default {JUDGE_MODEL})')
    parser.add_argument('--judge-votes', type=int, default=JUDGE_VOTES,
                        help='judge calls per document, each check keeping the median answer (default 1)')
    parser.add_argument('--max-usage', type=float, default=10,
                        help='stop once the 5-hour plan window rose this many points since the first run (default 10)')
    parser.add_argument('--max-window', type=float, default=90,
                        help='stop once the 5-hour plan window reaches this percentage (default 90)')
    parser.add_argument('--max-weekly', type=float,
                        help='stop once the 7-day plan window rose this many points since the first run')
    parser.add_argument('--max-cost', type=float, help='stop once the API-equivalent cost reaches this many USD')
    parser.add_argument('--timeout', type=int, default=900, help='seconds per session (default 900)')
    parser.add_argument('--session-factor', type=float, default=4,
                        help='kill a session once its output or input tokens pass this many times what the same '
                             'setup and case used before (its expectation; floors: '
                             f'{SESSION_FLOOR["out"]:,} out, {SESSION_FLOOR["in"]:,} in); 0 turns it off (default 4)')
    parser.add_argument('--session-max-usd', type=float,
                        help='kill a session once its estimated cost passes this many USD (a fitted price per token)')
    parser.add_argument('--max-overrun', type=float, default=1.5,
                        help='stop starting sessions once those finished cost this many times their expectation '
                             '(default 1.5; 0 turns it off)')
    parser.add_argument('--overrun-after', type=int, default=4,
                        help='sessions to finish before --max-overrun is checked (default 4)')
    parser.add_argument('--keep', action='store_true', help='keep the copies and their project folders')
    parser.add_argument('--dry-run', action='store_true', help='list the runs and build one copy per setup, no session')
    args = parser.parse_args()
    JUDGE_MODEL, JUDGE_VOTES = args.judge_model, args.judge_votes
    global LEDGER
    results_root = args.suite.resolve().parent if (args.regrade or args.snapshot or args.summary) else \
        (args.out or args.suite.resolve() / 'results')
    LEDGER = ledger_path(results_root)

    if args.summary:
        print(summary(args.suite), end='')
        return 0
    if args.snapshot:
        out = args.suite.resolve()
        records = [json.loads(line) for line in open(out / 'results.jsonl')]
        names = {r['setup'] for r in records}
        suite = suite_of(out)
        setups = [Setup(suite, conf) for conf in sorted((suite / 'setups').glob('*.conf')) if conf.stem in names]
        snapshot(out, setups, workspaces(), State(WS_HOME), note='Taken after the run: files edited since its start '
                                                                  'show their current state.')
        return 0
    if args.regrade:
        regrade(args.suite.resolve(), args.jobs)
        print(summary(args.suite), end='')
        return 0
    suite = args.suite.resolve()
    known = workspaces()
    setups = [Setup(suite, conf) for conf in sorted((suite / 'setups').glob('*.conf'))
              if not args.setup or any(fnmatch.fnmatch(conf.stem, g) for g in args.setup)]
    cases = [Case(folder) for folder in sorted((suite / 'cases').iterdir()) if (folder / 'prompt.md').is_file()
             if not args.case or any(fnmatch.fnmatch(folder.name, g) for g in args.case)]
    for setup in setups:
        if setup.workspace not in known:
            sys.exit(f'{setup.conf}: unknown workspace {setup.workspace!r} (known: {", ".join(known)})')
    plan = [(setup, case, n) for setup in setups for case in cases if case.applies(setup)
            for n in range(1, (args.runs or case.runs) + 1)]
    print(f'{len(plan)} runs: {len(setups)} setups, {len(cases)} cases', flush=True)
    state = State(args.reference)
    atexit.register(state.cleanup)   # also when a run fails
    print(f'reference: {state.name}', flush=True)
    expected = expectations(plan, suite)
    before = print_estimate(plan, suite, args, expected)
    if args.dry_run:
        for setup in setups:
            base = Path(tempfile.mkdtemp(prefix='session-eval.'))
            config = state.config(base)
            setup.apply_user(config)
            copy, project = setup.build(known[setup.workspace], base, state, config)
            size = subprocess.run(['du', '-sh', str(base)], capture_output=True, text=True).stdout.split()[0]
            print(f'{setup.name}: {copy} ({size}), memory {project / "memory"}, '
                  f'cases: {" ".join(c.name for c in cases if c.applies(setup))}')
            if not args.keep:
                shutil.rmtree(base)
                shutil.rmtree(project, ignore_errors=True)
        state.cleanup()
        return 0
    out = (args.out.resolve() if args.out else suite / 'results') / datetime.datetime.now().strftime('%Y-%m-%dT%H-%M-%S')
    out.mkdir(parents=True)
    (out / 'run.json').write_text(json.dumps({'suite': str(suite), 'reference': state.name,
                                              'argv': sys.argv[1:]}, indent=2) + '\n')
    snapshot(out, setups, known, state)
    runner = Runner(args, suite, out, state, expected)
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
        futures = [pool.submit(runner.run, setup, known[setup.workspace], case, n) for setup, case, n in plan]
        for future in futures:
            future.result()
    state.cleanup()
    judges = grade_all(out, args.jobs) if (out / 'results.jsonl').is_file() else (0.0, 0, 0)
    record_run(out, suite, state, before, plan_usage(), len(plan), args, runner.stopped, judges)
    print(summary(out), end='')
    if runner.stopped:
        print(f'Stopped early: {runner.stopped}. Results are partial.')
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
