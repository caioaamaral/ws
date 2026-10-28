#!/usr/bin/env python3
"""The instance's links to every workspace's documents, reports and metrics, and what goes with them.

Usage: links.py [--check] [--home <instance>] <root>

<root> is the workspace being kept. On the instance (<root> is <home>), for each workspace its .ws/config lists
([workspace "<name>"] path), never from a scan of the folders:
  - the links its [link "<name>"] sections declare, where the target exists: `at` is where the link goes in the
    instance, `to` what it points at, both with <ws path> and <ws> (the workspace's name) filled in; `each = workspace`
    makes one per workspace, `each = report` one per folder in the parent of `to`, whose last part is <report>.
    A group's folder on the way (plans/<group>/) is a plain folder. `keep` (optional, names separated by spaces)
    lists the instance's own entries in the folder that holds the links (`keep = jobs triggers` in ci/): a link that
    would go at one of them, or below one, is reported and not made. No section, no links;
  - the reports: a folder with a README.md, one or two levels below the parent of an `each = report` section's `to`
    (repports/<topic>/, repports/<package>/<report>/). A report whose README.md lists packages
    (`packages: [<ws>/<package>, <package>, ...]`, a bare name for the report's own workspace) has its folder written
    into the other listed workspaces' .claude/settings.local.json, permissions.additionalDirectories;
  - the packages: lists checked both ways: each package listed exists and a report index links the report, the
    package's (<reports>/<package>/README.md, `_` or `-`) or its workspace's (<reports>/README.md), never the report's
    own, and each package's report index (a package of the manifest or with a rule) that links such a report is
    listed by it. A package of the instance need only exist: the instance keeps no report index.
    A link from a package's rule is optional, never asked for.
On a workspace, it only reports whether the instance's links for that workspace are behind, and why.

It never replaces a file, folder or link it did not expect, never writes through a link, and never removes anything:
a path that is there and differs is reported with what is there, and an additionalDirectories entry no report asks
for any more is reported, not removed. A workspace path or a section that would leave the instance is reported and
skipped. --check changes nothing. Links are relative, so the
instance can move. Output: one line per finding, "<tag>\t<text>", tag one of section, ok, made, problem, note; exit 0
(a problem is in the output, not the status), 2 on a usage error.
"""

import json
import os
import re
import stat
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import unquote

EACH = ('workspace', 'report')
SKIP_ENTRIES = {'README.md', 'COLCON_IGNORE'}
# [text](target), [text](<target>), either with a "title"; the anchor left out
MD_LINK = re.compile(r'\]\(\s*(?:<([^>#]*)(?:#[^>]*)?>|([^)#\s]+)(?:#[^)\s]*)?)(?:\s+(?:"[^"]*"|\'[^\']*\'))?\s*\)')

out_lines = []


def emit(tag, text):
    out_lines.append(f'{tag}\t{text}')


def git_conf(path, *args):
    result = subprocess.run(['git', 'config', '-f', str(path), *args], capture_output=True, text=True)
    return result.stdout if result.returncode == 0 else ''


def conf_entries(path, pattern):
    """(key, value) for each entry matching pattern; --null, since a subsection name may hold spaces."""
    entries = []
    for record in git_conf(path, '--null', '--get-regexp', pattern).split('\0'):
        key, _, value = record.partition('\n')
        if key:
            entries.append((key, value))
    return entries


def outside(value):
    """Whether a relative path from the config leaves the folder it is read from."""
    return not value or value.startswith('/') or '..' in Path(value).parts


def listed(home):
    """The workspaces the instance lists: (name, relative path), in its config's order."""
    rows = []
    for key, rel in conf_entries(home / '.ws' / 'config', r'^workspace\..*\.path$'):
        name = key[len('workspace.'):-len('.path')]
        if name:
            rows.append((name, rel.strip().rstrip('/')))
    return rows


def link_sections(home):
    """The instance's [link "<name>"] sections, in its config's order: [(name, {at, to, each, keep?})]."""
    sections = {}
    for key, value in conf_entries(home / '.ws' / 'config', r'^link\..*\.(at|to|each|keep)$'):
        name, _, var = key[len('link.'):].rpartition('.')
        sections.setdefault(name, {})[var] = value.strip()
    return list(sections.items())


def section_problem(section):
    """Why a [link] section cannot be applied, or None."""
    at, to, each = section.get('at', ''), section.get('to', ''), section.get('each', '')
    if not at or not to or each not in EACH:
        return f'needs at, to and each ({" or ".join(EACH)})'
    for value in (at, to):
        if outside(value):
            return f'{value}: a path inside the instance, relative, without ..'
    if not to.startswith('<ws path>/'):
        return f'to = {to}: starts with <ws path>/, inside the workspace'
    if at.startswith('<ws path>'):
        return f'at = {at}: a link goes in the instance, not inside a workspace'
    if '<ws path>' not in at and '<ws>' not in at:
        return f'at = {at}: names the workspace (<ws path> or <ws>), or every workspace gets the same link'
    if each == 'report' and (Path(to).name != '<report>' or '<report>' not in at):
        return 'each = report: <report> ends `to` and appears in `at`'
    return None


def fill(pattern, name, rel, report=''):
    return pattern.replace('<ws path>', rel).replace('<ws>', name).replace('<report>', report)


def shown(path, home):
    try:
        return str(Path(path).relative_to(home))
    except ValueError:
        return str(path)


def report_parents(home, name, rel, sections):
    """The folders of a workspace's reports: the parent of each `each = report` section's `to`."""
    parents = []
    for _, keys in sections:
        if keys['each'] == 'report':
            parent = home / fill(str(Path(keys['to']).parent), name, rel)
            if parent not in parents:
                parents.append(parent)
    return parents


def reports_in(parent):
    """The reports below a report folder: each folder with a README.md, one or two levels down."""
    found = []
    for folder in folders_in(parent):
        if (folder / 'README.md').is_file():
            found.append(folder)
        found += [sub for sub in folders_in(folder) if (sub / 'README.md').is_file()]
    return found


def kept_entry(keys, link, home):
    """The entry of the section's `keep` that link would take or go below (`at` = ci/<ws path>, link ci/jobs/x:
    ci/jobs), or None."""
    keep = keys.get('keep', '').split()
    folder = Path(keys['at'].split('<', 1)[0])
    parts = link.relative_to(home).parts[len(folder.parts):]
    return folder / parts[0] if parts and parts[0] in keep else None


def expected_links(home, workspaces, sections):
    """{link path: (relative target, what it is)} for the given workspaces and valid [link] sections; a link at an
    entry the section keeps is reported, not wanted."""
    want = {}
    for name, rel in workspaces:
        if not (home / rel / '.ws' / 'config').is_file():
            continue
        for section, keys in sections:
            if keys['each'] == 'workspace':
                targets = [(home / fill(keys['to'], name, rel), '')]
            else:
                parent = home / fill(str(Path(keys['to']).parent), name, rel)
                targets = [(report, report.name) for report in folders_in(parent)]
            for target, report in targets:
                if target.is_dir():
                    link = home / fill(keys['at'], name, rel, report)
                    what = f'{name}\'s {section}' + (f' {report}' if report else '')
                    kept = kept_entry(keys, link, home)
                    if kept:
                        emit('problem', f'{shown(link, home)}: {kept} is the instance\'s own ([link "{section}"] '
                                        f'keep), so the link to {what} is not made (move the workspace)')
                        continue
                    want[link] = (os.path.relpath(target, link.parent), what)
    return want


def folders_in(parent):
    if not parent.is_dir() or parent.is_symlink():
        return []
    return sorted(p for p in parent.iterdir()
                  if p.is_dir() and not p.is_symlink() and p.name not in SKIP_ENTRIES and not p.name.startswith('.'))


def through_link(path, home):
    """The first folder between home and path (excluded) that is a link or not a folder, or None."""
    current = home
    for part in path.relative_to(home).parts[:-1]:
        current = current / part
        if current.is_symlink() or (current.exists() and not current.is_dir()):
            return current
    return None


def what_is_there(path):
    if path.is_symlink():
        return f'a link to {os.readlink(path)}'
    if path.is_dir():
        return 'a folder'
    return 'a file'


def keep_links(home, want, check, only_report):
    gaps = 0
    made = 0
    for link in sorted(want):
        target, what = want[link]
        if link.is_symlink() and (os.readlink(link) == target or
                                  (link.parent / os.readlink(link)).resolve() == (link.parent / target).resolve()):
            continue
        blocked = through_link(link, home)
        if blocked:
            emit('problem', f'{shown(link, home)}: {shown(blocked, home)} is {what_is_there(blocked)}, '
                            'so the link is not made (move it, then run again)')
            gaps += 1
            continue
        if link.is_symlink() or link.exists():
            emit('problem', f'{shown(link, home)}: {what_is_there(link)}, not the link to {target} '
                            f'({what}): left as it is, move it by hand')
            gaps += 1
            continue
        if check or only_report:
            emit('problem', f'{shown(link, home)}: missing (-> {target}, {what})')
            gaps += 1
            continue
        link.parent.mkdir(parents=True, exist_ok=True)
        os.symlink(target, link)
        emit('made', f'{shown(link, home)} -> {target}')
        made += 1
    return gaps, made


def link_tops(sections):
    """The instance's folders that hold the sections' links (plans, experiments...), in order."""
    return list(dict.fromkeys(Path(keys['at']).parts[0] for _, keys in sections))


def unexpected_links(home, want, workspaces, sections):
    """Links in the instance's link folders that the step would not make (a workspace gone, a report renamed)."""
    found = []
    for top in (home / name for name in link_tops(sections)):
        if top.is_symlink() or not top.is_dir():
            continue
        # no deeper than the sections' links go
        depth = max([len(Path(fill(keys['at'], 'ws', rel, 'r')).parts) - 1 for _, keys in sections
                     if Path(keys['at']).parts[0] == top.name for _, rel in workspaces] or [1])
        for dirpath, dirnames, filenames in os.walk(top):
            if len(Path(dirpath).relative_to(top).parts) + 1 >= depth:
                dirnames_seen, dirnames[:] = list(dirnames), []   # no deeper than a workspace's path
                dirnames = dirnames_seen
            for entry in dirnames + filenames:
                path = Path(dirpath) / entry
                if path.is_symlink() and path not in want:
                    target = os.readlink(path)
                    # only links into a workspace's folders, even gone: the instance's own links are not ours to judge
                    written = Path(os.path.normpath(path.parent / target))
                    resolved = (path.parent / target).resolve()
                    if any(_inside(written, home / rel) or _inside(resolved, (home / rel).resolve())
                           for _, rel in workspaces):
                        found.append((path, target))
    return found


def _inside(path, folder):
    try:
        path.relative_to(folder)
        return True
    except ValueError:
        return False


# --- the packages: lists -----------------------------------------------------------------------------------------

def uncomment(value):
    """A YAML value without its comment (` # ...`)."""
    return re.sub(r'(^|\s)#.*$', '', value).strip()


def frontmatter_packages(readme):
    """The `packages:` list of a README's frontmatter, or None when it has none."""
    try:
        text = readme.read_text(errors='ignore')
    except OSError:
        return None
    text = text.replace('\r\n', '\n')
    if not text.startswith('---\n'):
        return None
    end = text.find('\n---', 4)
    if end < 0:
        return None
    lines = text[4:end].splitlines()
    for i, line in enumerate(lines):
        match = re.match(r'^packages:\s*(.*)$', line)
        if not match:
            continue
        value = uncomment(match.group(1))
        if value.startswith('['):
            return [v.strip().strip('\'"') for v in value.strip('[]').split(',') if v.strip()]
        if value:   # one package, not in a list
            return [value.strip('\'"')]
        items = []
        for item in lines[i + 1:]:
            m = re.match(r'^\s*-\s*(.+?)\s*$', item)
            if not m:
                break
            items.append(uncomment(m.group(1)).strip('\'"'))
        return items
    return None


def topics(home, workspaces, sections):
    """Every report that lists packages: (ws name, report folder, [(ws, package)])."""
    rows = []
    for name, rel in workspaces:
        for parent in report_parents(home, name, rel, sections):
            for report in reports_in(parent):
                packages = frontmatter_packages(report / 'README.md')
                if packages is None:
                    continue
                pairs = []
                for entry in packages:
                    ws, slash, package = entry.partition('/')
                    pairs.append((ws, package) if slash else (name, entry))
                rows.append((name, report, pairs))
    return rows


def md_links(document):
    """The relative links of a markdown file, resolved from its folder."""
    links = []
    for match in MD_LINK.finditer(document.read_text(errors='ignore')):
        target = unquote(match.group(1) or match.group(2) or '')
        if target and '://' not in target and not target.startswith('/'):
            links.append(Path(os.path.normpath(document.parent / target)))
    return links


def norm(package):
    return package.replace('_', '-')


def spellings(package):
    return list(dict.fromkeys((package, norm(package), package.replace('-', '_'))))


def is_package(ws_root, package):
    """A package of a workspace's .ws/manifest, or one with a rule."""
    manifest = ws_root / '.ws' / 'manifest'
    if any(git_conf(manifest, '--get', f'package.{name}.path').strip() for name in spellings(package)):
        return True
    return any((ws_root / '.claude' / 'rules' / f'{name}.md').is_file() for name in spellings(package))


def package_exists(ws_root, package, parents):
    """A package of a workspace: in its .ws/manifest, with a rule, or with a report folder."""
    return is_package(ws_root, package) or any((parent / name).is_dir() for parent in parents
                                                for name in spellings(package))


def check_packages(home, workspaces, rows, sections, instance=None):
    """Both ways: each listed package exists and a report index links the report, the package's
    (<reports>/<package>/README.md) or its workspace's (<reports>/README.md); each package's report index (a package
    of the manifest or with a rule) that links a report listing packages is one of them. A package of the instance
    need only exist: the instance keeps no report index. A rule's link to a report is optional."""
    paths = {name: home / rel for name, rel in workspaces}
    parents = {name: report_parents(home, name, rel, sections) for name, rel in workspaces}
    gaps = 0
    by_folder = {}
    for name, report, pairs in rows:
        by_folder[report.resolve()] = (name, report, pairs)
        for ws, package in pairs:
            label = f'{shown(report, home)}: packages: {ws}/{package}'
            if ws not in paths or not package:
                emit('problem', f'{label}: no workspace {ws!r} (entries are <ws>/<package>, or <package> of its own)')
                gaps += 1
                continue
            if not package_exists(paths[ws], package, parents[ws]):
                emit('problem', f'{label}: no package {package!r} in {ws} (its .ws/manifest, a rule or a report folder)')
                gaps += 1
                continue
            if ws == instance:
                continue
            # the package's index where there is one, and its workspace's (the report folder's own README.md); never
            # the report's own
            indexes = [i for parent in parents[ws]
                       for i in [parent / name / 'README.md' for name in spellings(package)] + [parent / 'README.md']
                       if i.parent.resolve() != report.resolve()]
            found = [i for i in indexes if i.is_file()]
            if not found:
                where = ' or '.join(shown(i, home) for i in indexes) or f'{ws}\'s report folder'
                emit('problem', f'{label}: no report index {where} to list it')
                gaps += 1
            elif not any(_inside(link.resolve(), report.resolve()) for i in found for link in md_links(i)):
                names = [shown(i, home) for i in found]
                emit('problem', f'{label}: ' + (f'{names[0]} does not link it' if len(names) == 1 else
                                                f'neither {" nor ".join(names)} links it'))
                gaps += 1
    innermost = sorted(by_folder.items(), key=lambda item: -len(item[0].parts))   # a topic inside another first
    for name, _ in workspaces:
        for parent in parents[name]:
            for folder in folders_in(parent):
                index = folder / 'README.md'
                # a topic's own README is no index, nor a folder that is no package
                if not index.is_file() or folder.resolve() in by_folder or not is_package(paths[name], folder.name):
                    continue
                for link in md_links(index):
                    for report_folder, (_, report, pairs) in innermost:
                        if not _inside(link.resolve(), report_folder):
                            continue
                        if (name, norm(folder.name)) not in {(ws, norm(p)) for ws, p in pairs}:
                            emit('problem', f'{shown(index, home)} links {shown(report, home)}, whose packages: does '
                                            f'not list {name}/{folder.name}')
                            gaps += 1
                        break
    return gaps


# --- the group reports' folders in the other workspaces' settings ------------------------------------------------

def read_settings(path):
    """A settings file's JSON and its additionalDirectories, or raise ValueError when its shape is not a settings'."""
    settings = json.loads(path.read_text()) if path.exists() else {}
    if not isinstance(settings, dict):
        raise ValueError('not a JSON object')
    permissions = settings.get('permissions', {})
    if not isinstance(permissions, dict):
        raise ValueError('permissions is not an object')
    have = permissions.get('additionalDirectories', [])
    if not isinstance(have, list) or not all(isinstance(d, str) for d in have):
        raise ValueError('permissions.additionalDirectories is not a list of paths')
    return settings, have


def write_in_place(path, text):
    """Replace a file's text through its real path (a link stays a link), keeping its mode."""
    real = path.resolve()
    real.parent.mkdir(parents=True, exist_ok=True)
    try:
        mode = stat.S_IMODE(real.stat().st_mode)
    except FileNotFoundError:
        umask = os.umask(0)
        os.umask(umask)
        mode = 0o666 & ~umask
    fd, tmp = tempfile.mkstemp(dir=real.parent, prefix='.settings.')
    with os.fdopen(fd, 'w') as out:
        out.write(text)
    os.chmod(tmp, mode)
    os.replace(tmp, real)


def keep_additional_dirs(home, workspaces, rows, check, sections):
    paths = {name: home / rel for name, rel in workspaces}
    want = {name: [] for name in paths}
    for name, report, pairs in rows:
        for ws, _ in pairs:
            if ws in want and ws != name:
                folder = str(report.resolve())
                if folder not in want[ws]:
                    want[ws].append(folder)
    parents = [p.resolve() for name, rel in workspaces for p in report_parents(home, name, rel, sections)]
    gaps = 0
    for ws, folders in want.items():
        settings_path = paths[ws] / '.claude' / 'settings.local.json'
        try:
            settings, have = read_settings(settings_path)
        except (OSError, ValueError) as error:   # json.JSONDecodeError is a ValueError
            emit('problem', f'{shown(settings_path, home)}: unreadable ({error}), left as it is')
            gaps += 1
            continue
        # an entry inside a report folder that no report asks for: maybe the user's, so only said
        for d in have:
            if d not in folders and any(_inside(Path(d), parent) for parent in parents):
                emit('note', f'{shown(settings_path, home)}: additionalDirectories lists {shown(d, home)}, which no '
                             'report\'s packages: asks for: remove it by hand if it is not yours')
        added = [d for d in folders if d not in have]
        if not added:
            continue
        change = ', '.join(f'+{shown(d, home)}' for d in added)
        if check:
            emit('problem', f'{shown(settings_path, home)}: additionalDirectories to update ({change})')
            gaps += 1
            continue
        settings.setdefault('permissions', {})['additionalDirectories'] = have + added
        write_in_place(settings_path, json.dumps(settings, indent=2, ensure_ascii=False) + '\n')
        emit('made', f'{shown(settings_path, home)}: additionalDirectories ({change})')
    return gaps


# --- run ---------------------------------------------------------------------------------------------------------

def main(argv):
    try:
        return run(argv)
    except Exception as error:   # the links made so far are reported, and the caller goes on
        emit('problem', f'lib/ws/links.py stopped: {type(error).__name__}: {error}')
        print('\n'.join(out_lines))
        return 0


def run(argv):
    check, home, root = False, None, None
    args = list(argv)
    while args:
        arg = args.pop(0)
        if arg in ('-h', '--help'):
            print(__doc__.strip())
            return 0
        if arg == '--check':
            check = True
        elif arg == '--home':
            if not args:
                print('links.py: --home needs a path', file=sys.stderr)
                return 2
            home = args.pop(0)
        elif arg.startswith('-') or root:
            print(f'links.py: unexpected argument {arg!r}', file=sys.stderr)
            return 2
        else:
            root = arg
    if not root:
        print('links.py: give the workspace root', file=sys.stderr)
        return 2
    home = Path(home or os.environ.get('WS_HOME') or Path.home() / 'ws').resolve()
    root = Path(root).resolve()
    if git_conf(home / '.ws' / 'config', '--get', 'workspace.kind').strip() != 'instance':
        emit('ok', f'no instance at {home}: no links to keep')
        print('\n'.join(out_lines))
        return 0
    rows = listed(home)
    bad_paths = [(n, r) for n, r in rows if outside(r)]
    rows = [row for row in rows if row not in bad_paths]
    workspaces = [(n, r) for n, r in rows if (home / r / '.ws' / 'config').is_file()]
    missing = [(n, r) for n, r in rows if (n, r) not in workspaces]
    sections, bad = [], []
    for name, keys in link_sections(home):
        problem = section_problem(keys)
        if problem:
            bad.append((name, problem))
        else:
            sections.append((name, keys))

    if root != home:
        mine = [(n, r) for n, r in workspaces if (home / r).resolve() == root]
        if not mine:
            emit('ok', 'not listed by the instance: no links of its own there')
        else:
            gaps, _ = keep_links(home, expected_links(home, mine, sections), True, True)
            problems = [line.split('\t', 1)[1] for line in out_lines if line.startswith('problem\t')]
            out_lines[:] = [line for line in out_lines if not line.startswith('problem\t')]
            missing_links = [text for text in problems if ': missing (' in text]
            for text in problems:
                if text not in missing_links:
                    emit('note', f'the root\'s links: {text}')
            if missing_links:
                emit('note', f'the root\'s links are out of date for this workspace ({len(missing_links)}): '
                             f'ws -C {git_conf(home / ".ws" / "config", "--get", "workspace.name").strip()} '
                             'housekeeping')
            if not gaps:
                emit('ok', 'the root\'s links to this workspace are up to date')
        print('\n'.join(out_lines))
        return 0

    tops = link_tops(sections)
    emit('section', 'the instance\'s links (' + (', '.join(f'{top}/' for top in tops) or 'none declared') + ')')
    for name, problem in bad:
        emit('problem', f'.ws/config: [link "{name}"]: {problem}; skipped')
    for name, rel in bad_paths:
        emit('problem', f'.ws/config: [workspace "{name}"] path = {rel}: a path inside the instance, relative, '
                        'without ..; skipped')
    if not sections and not bad:
        emit('ok', 'no [link "<name>"] section in .ws/config: no links to keep')
    for name, rel in missing:
        emit('note', f'{name}: listed at {rel}, not there (ws bootstrap clones it)')
    want = expected_links(home, workspaces, sections)
    gaps, made = keep_links(home, want, check, False)
    stray = unexpected_links(home, want, workspaces, sections)
    for path, target in stray:
        emit('problem', f'{shown(path, home)} -> {target}: a link the step would not make (a workspace or report '
                        'gone?): remove it by hand')
    if sections and not gaps and not stray:
        emit('ok', f'{len(want)} link(s) for {len(workspaces)} workspace(s)' + (f', {made} made' if made else ''))

    rows = topics(home, workspaces, sections)
    emit('section', 'the topics\' packages: lists, and their folders in the other workspaces\' settings')
    # a report may list a package of the instance itself (its tools/), named by the instance's name
    instance = git_conf(home / '.ws' / 'config', '--get', 'workspace.name').strip()
    everyone = workspaces + ([(instance, '.')] if instance and instance not in dict(workspaces) else [])
    gaps = check_packages(home, everyone, rows, sections, instance)
    gaps += keep_additional_dirs(home, everyone, rows, check, sections)
    if not gaps:
        emit('ok', f'{len(rows)} report(s) list packages' + (', each linked both ways' if rows else ''))
    print('\n'.join(out_lines))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
