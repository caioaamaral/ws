"""ws housekeeping: check the active workspace's layout; fix what is mechanical, list the rest

Usage: ws housekeeping [--check] [--no-gh]
Checks: packages/ against .ws/manifest, markdown links and anchors, the kind indexes (issues/, prs/, plans/,
docs/adr/) list every file, COLCON_IGNORE in the workspace folders (kinds autoproj and unreal-dev; packages has no colcon),
env.sh newer than the buildconf (autoproj), PR drafts whose PR is posted (gh), the instance's files left out of an
isolated workspace's sessions (claudeMdExcludes), mdquill's [lookup] root and order in .ws/mdquill/config, the
instance's links to every workspace's documents, reports and metrics with the topics' packages: lists (ws.lib.links;
in a workspace, only whether the root is behind), the closed requests past the kept days, and lists the handoffs,
the entrypoints waiting for a refresh and the stale sessions. Without --check it runs `ws manifest sync`, creates the
missing COLCON_IGNORE files, writes claudeMdExcludes and the lookup lines, makes the missing links and deletes the old
closed requests; the rest is reported with the command that fixes it. --check changes nothing and exits 1 when
something is wrong. --no-gh skips the PR lookups.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable

from .. import console
from ..config import ConfigError, ConfigFile
from ..context import Context
from ..workspace import Workspace, Workspaces

log = logging.getLogger('ws.commands.housekeeping')
HELP = __doc__.split('\n', 2)[2].rstrip('\n')

COLCON_FOLDERS = ('packages', 'docs', 'plans', 'repports', 'issues', 'prs', 'scratchpads', 'archived', 'presentations')
INDEX_KINDS = ('issues', 'prs', 'plans', 'docs/adr')
INDEX_SKIPPED = ('images', 'doc', 'out', 'node_modules')
INDEX_LINK = re.compile(r'\]\(([^)#\s]+)(?:#[^)]*)?\)')
MARKDOWN_TARGETS = ('README.md', 'CLAUDE.md', '.claude', 'docs', 'plans', 'issues', 'prs', 'repports', 'presentations')
BROKEN = re.compile(r': (missing file|missing anchor|undefined reference)')
SHOWN_BROKEN = 15
REFRESH = re.compile(r'^Entrypoint `([^`]*)` is waiting for a refresh')


class Report:
    """The lines of a run, each printed at once through say, and the problems counted."""

    def __init__(self, say: Callable[..., None]):
        self.say = say
        self.problems = 0

    def section(self, title: str) -> None:
        self.say('', title)

    def ok(self, text: str) -> None:
        self.say(f'   ok: {text}')

    def problem(self, text: str) -> None:
        self.say(f'   {text}')
        self.problems += 1

    def fixed(self, text: str) -> None:
        self.say(f'   fixed: {text}')

    def note(self, text: str) -> None:
        self.say(f'   {text}')


def ws_command(context: Context, root: Path, *args: str) -> subprocess.CompletedProcess:
    """`ws -C <root> <args>` of this checkout, its output captured, as the bash command ran it."""
    env = dict(context.environ, WS_TOOL=str(context.tool), WS_HOME=str(context.home))
    return subprocess.run([str(context.tool / 'bin' / 'ws'), '-C', str(root), *args], env=env, capture_output=True,
                          text=True)


def _home_shown(context: Context, path: Path) -> str:
    """${path/#$HOME/\\~}: the home at the start of a path as ~."""
    text, home = str(path), str(context.user_home)
    return '~' + text[len(home):] if home and text.startswith(home) else text


# --- packages/ follows .ws/manifest ------------------------------------------------------------------------------

def manifest_packages(root: Path) -> dict[str, str]:
    """The manifest's packages: name -> path, as `git config -f .ws/manifest --get-regexp` lists them."""
    wanted: dict[str, str] = {}
    for key, value in ConfigFile(root / '.ws' / 'manifest', strict=False).get_regexp(r'^package\..*\.path$'):
        wanted[key[len('package.'):-len('.path')]] = (value or '').strip()
    return wanted


def check_manifest(context: Context, root: Path, check: bool, report: Report) -> None:
    report.section('packages/ and .ws/manifest')
    manifest = root / '.ws' / 'manifest'
    wanted = manifest_packages(root) if manifest.is_file() else {}
    mismatches = []
    for package, path in wanted.items():
        link = root / 'packages' / package
        if not link.is_symlink():
            mismatches.append(f'{package}: in the manifest, no link in packages/')
        elif os.readlink(link) != f'../{path}':
            mismatches.append(f'{package}: links to {os.readlink(link)}, the manifest says {path}')
        elif not link.exists():
            mismatches.append(f'{package}: {path} does not exist (broken link)')
    packages = root / 'packages'
    if packages.is_dir():
        for link in sorted(packages.iterdir()):
            if link.name.startswith('.') or not link.is_symlink():
                continue
            if not wanted.get(link.name):
                mismatches.append(f'{link.name}: a link in packages/, not in the manifest')
    if not manifest.is_file() and mismatches:
        report.problem('no .ws/manifest, but packages/ holds links (ws manifest add <name>... records them)')
    elif not manifest.is_file():
        report.ok('no .ws/manifest and no package linked')
    elif not mismatches:
        report.ok(f'{len(wanted)} package(s), packages/ matches')
    elif check:
        for line in mismatches:
            report.problem(line)
        report.note('fix: ws manifest sync')
    else:
        synced = ws_command(context, root, 'manifest', 'sync')
        sys.stderr.write(synced.stderr)
        for line in synced.stdout.splitlines():
            report.say(f'   {line}')
        # what sync could not fix (a path that does not exist) stays a problem
        for package, path in wanted.items():
            if not (root / 'packages' / package).exists():
                report.problem(f'{package}: {path} does not exist (ws manifest remove {package}?)')
        report.fixed('ran ws manifest sync')


# --- COLCON_IGNORE, env.sh ----------------------------------------------------------------------------------------

def check_colcon_ignore(root: Path, check: bool, report: Report) -> None:
    report.section('COLCON_IGNORE in the workspace folders')
    missing = [folder for folder in COLCON_FOLDERS
               if (root / folder).is_dir() and not (root / folder / 'COLCON_IGNORE').exists()]
    if not missing:
        report.ok('every workspace folder has one')
    elif check:
        for folder in missing:
            report.problem(f'{folder}/ has no COLCON_IGNORE')
    else:
        for folder in missing:
            (root / folder / 'COLCON_IGNORE').open('w').close()
            report.fixed(f'created {folder}/COLCON_IGNORE')


def _newer(folder: Path, since: int, depth: int = 1, max_depth: int = 2):
    """The files of the buildconf newer than since, as `find <folder> -maxdepth 2 -type f \\( -name '*.yml' -o -name
    '*.rb' -o -name manifest \\) -newer env.sh` walks them: in the folders' order, a folder entered where it is met."""
    try:
        entries = list(os.scandir(folder))
    except OSError:
        return
    for entry in entries:
        if entry.is_file(follow_symlinks=False):
            if (entry.name.endswith(('.yml', '.rb')) or entry.name == 'manifest') and \
                    entry.stat(follow_symlinks=False).st_mtime_ns > since:
                yield Path(entry.path)
        elif entry.is_dir(follow_symlinks=False) and depth < max_depth:
            yield from _newer(Path(entry.path), since, depth + 1, max_depth)


def check_env_sh(root: Path, report: Report) -> None:
    report.section('env.sh and the buildconf')
    env_sh = root / 'env.sh'
    if not env_sh.is_file():
        report.problem('no env.sh (bootstrap the workspace, then aup)')
        return
    newer = []
    for path in _newer(root / 'autoproj', os.lstat(env_sh).st_mtime_ns):
        newer.append(str(path)[len(str(root)) + 1:])
        if len(newer) == 3:
            break
    if newer:
        report.problem(f'the buildconf changed after env.sh was written ({"".join(f"{n} " for n in newer)}): run aup')
    else:
        report.ok('env.sh is newer than the buildconf')


# --- an isolated workspace loads nothing of the instance ---------------------------------------------------------

def excludes(path: Path, home: str, isolated: bool, check: bool) -> tuple[str, str]:
    """workspace.isolated = true: the workspace's .claude/settings.local.json skips the instance's CLAUDE.md and rules
    by their real paths; turned off, those entries go. Other entries of the setting are the user's and stay. Returns
    (ok, fixed or problem, the text)."""
    ours = [f'{home}/CLAUDE.md', f'{home}/.claude/rules/**']
    try:
        with open(path) as source:
            settings = json.load(source)
    except FileNotFoundError:
        settings = {}
    except (OSError, json.JSONDecodeError) as error:
        return 'problem', f'.claude/settings.local.json unreadable ({error})'
    if not isinstance(settings, dict):
        return 'problem', '.claude/settings.local.json unreadable (not a JSON object)'
    have = settings.get('claudeMdExcludes', [])
    if not isinstance(have, list):  # bash's inline Python failed here, its traceback reported as the problem
        return 'problem', '.claude/settings.local.json unreadable (claudeMdExcludes is not a list)'
    want = have + [e for e in ours if e not in have] if isolated else [e for e in have if e not in ours]
    if want == have:
        return 'ok', 'isolated, the instance left out' if isolated else 'not isolated, the instance loads'
    if check:
        return 'problem', ('isolated, but the instance still loads' if isolated else
                           'not isolated, but the instance is left out')
    if want:
        settings['claudeMdExcludes'] = want
    else:
        settings.pop('claudeMdExcludes', None)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(f'{path}.tmp', 'w') as out:
        json.dump(settings, out, indent=2)
        out.write('\n')
    os.replace(f'{path}.tmp', path)
    return 'fixed', (('wrote' if isolated else 'removed') +
                     ' the instance in claudeMdExcludes (.claude/settings.local.json)')


def check_excludes(context: Context, workspace: Workspace, check: bool, report: Report) -> None:
    report.section('the instance in Claude Code (claudeMdExcludes)')
    tag, text = excludes(workspace.root / '.claude' / 'settings.local.json', os.path.realpath(context.home),
                         workspace.isolated, check)
    if tag == 'ok':
        report.ok(text)
    elif tag == 'fixed':
        report.fixed(text)
    else:
        report.problem(text)
        if check:
            report.note('fix: ws housekeeping')


# --- mdquill's lookup policy, the instance's links --------------------------------------------------------------

def _tagged(report: Report, findings) -> None:
    for tag, text in findings:
        if tag == 'section':
            report.section(text)
        elif tag == 'ok':
            report.ok(text)
        elif tag in ('fixed', 'made'):
            report.fixed(f'made {text}' if tag == 'made' else text)
        elif tag == 'note':
            report.note(text)
        elif tag == 'problem':
            report.problem(text)


def check_lookup(context: Context, workspace: Workspace, check: bool, report: Report) -> None:
    """The lines of .ws/mdquill/config mdquill's walk reads (ws.documents.setup.lookup_lines): root = true in the
    instance's scope (and order = outer-first when lookup.order = instance-first) and in an isolated workspace's."""
    from ..documents import DocumentError, setup
    report.section("mdquill's lookup policy (.ws/mdquill/config)")
    try:
        found = setup.lookup_lines(context, workspace, fix=not check)
    except (DocumentError, ConfigError, OSError) as error:
        found = [('problem', f'ws document --lookup failed: ws document: {error}')]
    if not found:
        report.ok('mdquill is not installed: nothing to check')
    _tagged(report, found)


def check_links(context: Context, workspace: Workspace, check: bool, report: Report) -> None:
    """ws.lib.links: on the instance it makes the links and checks the packages: lists; in a workspace it only says
    whether the root is behind, since a workspace's run writes nothing outside its folder."""
    from ..lib import links
    if not workspace.is_instance:
        report.section("the instance's links to this workspace")
    home = workspace.root if workspace.is_instance else context.home
    _tagged(report, links.findings(workspace.root, home, check))


# --- closed requests ----------------------------------------------------------------------------------------------

def check_requests(context: Context, root: Path, check: bool, report: Report) -> None:
    """Writing a request prunes the old closed ones; this pass does it for a session that gets no new request."""
    if not (root / '.ws' / 'agents' / 'requests').is_dir():
        return
    report.section('closed requests (.ws/agents/requests/)')
    result = ws_command(context, root, 'claude', 'request', '--prune', *(['--check'] if check else []))
    pruned = (result.stdout + result.stderr).rstrip('\n')
    if result.returncode:
        pruned = f'failed: {pruned}'
    if pruned.startswith('0 '):
        report.ok('none past the kept days')
    elif pruned.endswith('to delete'):
        report.note(f'{pruned} (ws housekeeping deletes them)')
    elif pruned.startswith('failed:'):
        report.problem(f'ws claude request --prune {pruned}')
    else:
        report.fixed(pruned)


# --- kind indexes -------------------------------------------------------------------------------------------------

def unindexed(root: Path) -> list[str]:
    """The files of issues/, prs/, plans/ and docs/adr/ (and one folder down) that no README.md of theirs links."""
    lines = []
    for kind in INDEX_KINDS:
        base = os.path.join(root, kind)
        if not os.path.isdir(base):
            continue
        files, listed, indexes = set(), set(), []
        for dirpath, dirnames, filenames in os.walk(base):
            depth = os.path.relpath(dirpath, base).count(os.sep) + (dirpath != base)
            dirnames[:] = [d for d in dirnames if d not in INDEX_SKIPPED] if depth < 1 else []
            for name in filenames:
                path = os.path.join(dirpath, name)
                if name == 'README.md':
                    indexes.append(path)
                elif name.endswith('.md'):
                    files.add(os.path.normpath(path))
        for index in indexes:
            with open(index, errors='ignore') as source:
                for target in INDEX_LINK.findall(source.read()):
                    if '://' not in target:
                        listed.add(os.path.normpath(os.path.join(os.path.dirname(index), target)))
        if files and not indexes:
            lines.append(f'{kind}/: {len(files)} file(s) and no README.md index')
            continue
        for path in sorted(files - listed):
            lines.append(f'{os.path.relpath(path, root)}: in no index ({kind}/README.md or its folder\'s README.md)')
    return lines


def check_indexes(root: Path, report: Report) -> None:
    report.section('kind indexes (issues/, prs/, plans/, docs/adr/)')
    lines = unindexed(root)
    if not lines:
        report.ok('every file is listed')
        return
    for line in lines:
        report.problem(line)
    report.note('fix: add the rows by hand (or drop the file)')


# --- markdown links and anchors -----------------------------------------------------------------------------------

def check_markdown(context: Context, root: Path, report: Report) -> None:
    """Only links and anchors: the style of a package's documents is its own session's business."""
    report.section('markdown links and anchors')
    targets = [target for target in MARKDOWN_TARGETS if (root / target).exists()]
    if not targets:
        report.ok('no markdown')
        return
    result = subprocess.run([sys.executable, str(context.tool / 'scripts' / 'linters' / 'markdown.py'), '--quiet',
                             *targets], cwd=root, env=context.environ, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True)
    lines = result.stdout.rstrip('\n').split('\n')
    broken = [line for line in lines if BROKEN.search(line)]
    if not broken:
        summary = lines[-1][len('lint-markdown: '):] if lines[-1].startswith('lint-markdown: ') else lines[-1]
        report.ok(f'no broken link or anchor ({summary})')
        return
    for line in broken[:SHOWN_BROKEN]:
        report.say(f'   {line}')
    if len(broken) > SHOWN_BROKEN:
        report.note(f'... {len(broken) - SHOWN_BROKEN} more')
    report.problem(f'{len(broken)} broken link(s) or anchor(s): fix them (lint-markdown <file>)')


# --- PR drafts whose PR is posted ---------------------------------------------------------------------------------

def draft_branch(draft: Path) -> str:
    """The `branch:` of a draft's frontmatter, read as `sed -n '/^---$/,/^---$/s/^branch:[[:space:]]*//p' | head -1`
    reads it: in any block between two `---` lines; '' when there is none."""
    inside = False
    for line in draft.read_text(errors='surrogateescape').split('\n'):
        if not inside:
            if line != '---':
                continue
            inside, starting = True, True
        else:
            starting = False
        match = re.match(r'branch:[ \t\n\r\f\v]*', line)
        if match:
            return line[match.end():]
        if not starting and line == '---':
            inside = False
    return ''


def origin_repo(root: Path, package: str) -> str:
    """The <owner>/<name> of the package's clone's origin, '' when none is found."""
    repo = ''
    for folder in (root / 'src' / package.replace('-', '_'), root / 'src' / package,
                   root / 'packages' / package.replace('-', '_')):
        if folder.is_dir():
            result = subprocess.run(['git', '-C', str(folder), 'remote', 'get-url', 'origin'], capture_output=True,
                                    text=True)
            repo = result.stdout.rstrip('\n')
            if result.returncode == 0:
                break
    repo = re.sub(r'^(git@[^:]+:|https?://[^/]+/)', '', repo, count=1, flags=re.M)
    return re.sub(r'\.git$', '', repo, flags=re.M)


def posted_url(context: Context, repo: str, branch: str) -> str | None:
    """The URL of the branch's PR (any state) by gh, '' when there is none; None when gh fails or takes 20 s."""
    try:
        result = subprocess.run(['gh', 'pr', 'list', '--repo', repo, '--head', branch, '--state', 'all', '--json',
                                 'url', '-q', '.[0].url'], env=context.environ, capture_output=True, text=True,
                                timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout.rstrip('\n') if result.returncode == 0 else None


def check_drafts(context: Context, root: Path, gh: bool, report: Report) -> None:
    report.section('PR drafts (prs/)')
    # not through a link of the instance: that workspace checks its own
    drafts = [draft for draft in sorted((root / 'prs').glob('*/*.md'), key=str)
              if not draft.parent.is_symlink() and not draft.parent.name.startswith('.')
              and not draft.name.startswith('.')]
    has_gh = gh and shutil.which('gh', path=context.environ.get('PATH')) is not None
    posted = checked = 0
    for draft in drafts:
        if draft.name == 'README.md':
            continue
        branch = draft_branch(draft) or draft.stem   # prs/<package>/<branch>.md names the branch
        if not has_gh or not branch:
            continue
        repo = origin_repo(root, draft.parent.name)
        if not repo:
            continue
        checked += 1
        url = posted_url(context, repo, branch)
        if url:
            report.problem(f'{draft.relative_to(root)}: its PR is posted ({url}): archive the draft (archived/prs/, '
                           f'its row out of prs/README.md, one in archived/README.md: "posted as {url}")')
            posted += 1
    if not drafts:
        report.ok('no drafts')
    elif not has_gh:
        report.note(f'{len(drafts)} draft(s), PRs not looked up (--no-gh, or no gh)')
    elif posted == 0:
        report.ok(f'{checked} of {len(drafts)} draft(s) looked up, none posted')


# --- to look at (not counted as problems) -------------------------------------------------------------------------

def check_to_look_at(context: Context, root: Path, report: Report) -> None:
    report.section('to look at')
    handoffs = [path for path in sorted((root / '.claude' / 'handoffs').glob('*.md'), key=str)
                if path.name != 'README.md' and not path.name.startswith('.')]
    if handoffs:
        report.note('handoffs (delete one when its task is done):')
        for handoff in handoffs:
            day = time.strftime('%Y-%m-%d', time.localtime(handoff.stat().st_mtime))
            report.note(f'  {handoff.relative_to(root)}  ({day})')
    if (root / '.claude' / 'sessions.json').is_file():
        refresh = ws_command(context, root, 'claude', 'refresh').stdout
        pending = ' '.join(match.group(1) for match in map(REFRESH.match, refresh.split('\n')) if match)
        if pending:
            report.note(f'entrypoints waiting for a refresh: {pending} (ws claude refresh {pending})')
        listing = ws_command(context, root, 'claude', 'list', '--stale').stdout
        stale = sum(1 for line in listing.split('\n') if re.search('stale|legacy', line))
        if stale > 0:
            report.note(f'stale or legacy sessions: {stale} (ws claude list --stale; ws claude prune)')


# --- run ----------------------------------------------------------------------------------------------------------

def run(context: Context, workspace: Workspace, check: bool = False, gh: bool = True,
        say: Callable[..., None] = console.out) -> int:
    """The whole pass on a workspace, every line through say; returns the exit status: 1 when a problem is left, 0
    otherwise."""
    root = workspace.root
    report = Report(say)
    say(f'ws housekeeping: {workspace.name or "?"} ({workspace.kind or "?"}) at {_home_shown(context, root)}'
        + (', check only' if check else ''))
    check_manifest(context, root, check, report)
    if workspace.kind in ('autoproj', 'unreal-dev'):
        check_colcon_ignore(root, check, report)
    if workspace.kind == 'autoproj':
        check_env_sh(root, report)
    if workspace.kind != 'instance':
        check_excludes(context, workspace, check, report)
    check_lookup(context, workspace, check, report)
    check_links(context, workspace, check, report)
    check_requests(context, root, check, report)
    check_indexes(root, report)
    check_markdown(context, root, report)
    check_drafts(context, root, gh, report)
    check_to_look_at(context, root, report)
    say('')
    if report.problems:
        say(f'ws housekeeping: {report.problems} problem(s)'
            + ('; run ws housekeeping to fix the mechanical ones' if check else ''))
        return 1
    say('ws housekeeping: nothing to fix')
    return 0


def main(context: Context, args: list[str]) -> int:
    check, gh = False, True
    for arg in args:
        if arg in ('-h', '--help'):
            console.out(HELP, '')
            return 0
        if arg == '--check':
            check = True
        elif arg == '--no-gh':
            gh = False
        else:
            log.error("unknown argument '%s' (--check, --no-gh)", arg)
            return 2
    workspace = Workspaces(context).require('housekeeping')
    return run(context, workspace, check, gh)
