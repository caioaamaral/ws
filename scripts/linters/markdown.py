#!/usr/bin/env python3
"""Checks Markdown files: links, images and anchors, plus a few structural rules.

Usage: linters/markdown.py [--external] [--quiet] [FILE_OR_DIR...]    (default: current directory)

For every .md file (skipping .git, build, install, node_modules and history folders):
- relative links and images point at files or folders that exist, in any folder;
- #anchors exist in the target file, using GitHub's heading slugs (lowercase, punctuation dropped,
  spaces to dashes, underscores kept, duplicates numbered -1, -2...), plus explicit <a id/name> anchors;
- reference-style links ([text][ref]) have a definition;
- headings do not skip levels, code fences are closed;
- bare section numbers ("§13.2") are reported, since they are not clickable;
- an empty file, or one holding only its frontmatter, is a problem: a script that opened it for writing before its
  text was ready leaves it so;
- with --external, http(s) links answer (HEAD, then GET), which needs network access.
Links inside code spans and fenced code blocks are ignored. Exits 1 if anything is wrong.

A trackable file (`<name>.trailer.md`) is read through `mdtrailer cat` (else `mdtrack cat`), so only its document is
checked and its anchors counted, never the trailer after it; with neither tool installed, the file is a problem.

A folder's .lint-markdown exempts files under it that are not documents to fix, one rule per line, `#` comments:
  skip <glob>        the file is not checked (a test fixture, a copied run output);
  no-links <glob>    only its links are not checked (a text whose example links point into an imagined document).
Globs are relative to that folder, `*` crossing folders (`results/*/runs/*`). The rules of every folder above a file
count, a skip winning, for a file named on the command line too.
"""

import argparse
import fnmatch
import functools
import os
import re
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

SKIP_DIRS = {'.git', 'build', 'install', 'node_modules', 'history', 'log'}
FENCE = re.compile(r'^\s*(```|~~~)')
HEADING = re.compile(r'^(#{1,6})\s+(.*?)\s*#*\s*$')
INLINE_LINK = re.compile(r'(!?)\[((?:[^\[\]]|\[[^\]]*\])*)\]\(\s*<?([^)\s>]*)>?(?:\s+"[^"]*")?\s*\)')
REF_LINK = re.compile(r'(?<!\])\[((?:[^\[\]]|\[[^\]]*\])+)\]\[([^\]]*)\]')
REF_DEF = re.compile(r'^\s{0,3}\[([^\]]+)\]:\s*(\S+)', re.M)
HTML_ANCHOR = re.compile(r'<a\s+[^>]*(?:id|name)\s*=\s*["\']([^"\']+)["\']', re.I)
HTML_SRC = re.compile(r'<(?:img|a)\s+[^>]*(?:src|href)\s*=\s*["\']([^"\']+)["\']', re.I)
SECTION_NUMBER = re.compile(r'§\s*\d')
FRONTMATTER = re.compile(r'\A---[ \t]*\n.*?^---[ \t]*$', re.S | re.M)  # the first closing line ends it
EXEMPTIONS = '.lint-markdown'
TRAILER_SUFFIX = '.trailer.md'


class Unreadable(Exception):
    pass


@functools.lru_cache(maxsize=None)
def read_document(path):
    """The file's text; for a trackable file, its document without the trailer, read by the trailer's own tool."""
    path = str(path)
    if not path.endswith(TRAILER_SUFFIX):
        return Path(path).read_text(errors='ignore')
    tool = shutil.which('mdtrailer') or shutil.which('mdtrack')
    if not tool:
        raise Unreadable('a trackable file, and neither mdtrailer nor mdtrack is installed to read it')
    result = subprocess.run([tool, 'cat', path], capture_output=True)
    if result.returncode:
        raise Unreadable(f'{os.path.basename(tool)} cat fails: ' +
                         (result.stderr.decode(errors='ignore').strip().splitlines() or ['?'])[-1])
    return result.stdout.decode(errors='ignore')


def github_slug(text):
    # GitHub drops HTML tags and link targets outside inline code only: `<package>` keeps its text
    parts = re.split(r'(`+[^`]*`+)', text)
    for i in range(0, len(parts), 2):
        part = re.sub(r'<[^>]+>', '', parts[i])
        part = re.sub(r'!\[[^\]]*\]\([^)]*\)', '', part)
        parts[i] = re.sub(r'\[([^\]]*)\]\([^)]*\)', r'\1', part)
    text = ''.join(parts).replace('`', '').strip().lower()
    text = re.sub(r'[^\w\- ]', '', text)
    return text.replace(' ', '-')


def strip_code(lines, keep_inline=False):
    """Yields (line number, text) with fenced blocks, and unless keep_inline inline code, removed."""
    inside = None
    for number, line in enumerate(lines, 1):
        match = FENCE.match(line)
        if match:
            if inside is None:
                inside = match.group(1)
            elif match.group(1) == inside:
                inside = None
            yield number, ''
            continue
        if inside:
            yield number, ''
            continue
        yield number, line if keep_inline else re.sub(r'(`+)(?:(?!\1).)+\1', '', line)


@functools.lru_cache(maxsize=None)
def rules_in(folder):
    """The (action, glob) rules of a folder's .lint-markdown; a line that is not one stops the run."""
    path = Path(folder) / EXEMPTIONS
    if not path.is_file():
        return ()
    rules = []
    for number, line in enumerate(path.read_text(errors='ignore').splitlines(), 1):
        line = line.split('#', 1)[0].strip()
        if not line:
            continue
        action, _, glob = line.partition(' ')
        if action not in ('skip', 'no-links') or not glob.strip():
            sys.exit(f'{path}:{number}: expected "skip <glob>" or "no-links <glob>", got: {line}')
        rules.append((action, glob.strip()))
    return tuple(rules)


def exemption(path):
    """'skip', 'no-links' or None, from the .lint-markdown files of the folders above path."""
    found = None
    for folder in path.parents:
        for action, glob in rules_in(str(folder)):
            if fnmatch.fnmatch(path.relative_to(folder).as_posix(), glob):
                if action == 'skip':
                    return 'skip'
                found = 'no-links'
    return found


@functools.lru_cache(maxsize=None)
def anchors_of(path):
    try:
        lines = read_document(path).splitlines()
    except Unreadable:
        lines = Path(path).read_text(errors='ignore').splitlines()
    found, counts = set(), {}
    for _, line in strip_code(lines, keep_inline=True):
        match = HEADING.match(line)
        if match:
            slug = github_slug(match.group(2))
            count = counts.get(slug, 0)
            counts[slug] = count + 1
            found.add(slug if count == 0 else f'{slug}-{count}')
        found.update(HTML_ANCHOR.findall(line))
    return found


@functools.lru_cache(maxsize=None)
def external_ok(url):
    for method in ('HEAD', 'GET'):
        request = urllib.request.Request(url, method=method, headers={'User-Agent': 'lint-markdown'})
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                if response.status < 400:
                    return None
        except Exception as error:
            last = str(error)
            continue
    return last


def check_target(source, target, problems, number, check_external):
    if not target or target.startswith(('mailto:', 'tel:', 'data:')):
        return
    if re.match(r'[a-z][a-z0-9+.-]*://', target, re.I):
        if check_external and target.startswith(('http://', 'https://')):
            error = external_ok(target.split('#')[0])
            if error:
                problems.append((number, f'external link fails: {target} ({error})'))
        return
    path, _, fragment = target.partition('#')
    path = urllib.request.unquote(path.split('?')[0])
    resolved = source if not path else (source.parent / path).resolve() if not path.startswith('/') \
        else Path(path)
    if path and not resolved.exists():
        problems.append((number, f'missing file: {target}'))
        return
    if fragment and resolved.suffix == '.md' and resolved.is_file():
        if urllib.request.unquote(fragment) not in anchors_of(str(resolved)):
            problems.append((number, f'missing anchor: {target}'))


def check_file(path, check_external, links=True):
    problems = []
    try:
        text = read_document(path)
    except Unreadable as error:
        return [(1, str(error))]
    if not text.strip():
        return [(1, 'empty file (written before its text was ready?)')]
    frontmatter = FRONTMATTER.match(text)
    if frontmatter and not text[frontmatter.end():].strip():
        return [(1, 'only frontmatter, no document after it')]
    lines = text.splitlines()
    definitions = {name.lower() for name, _ in REF_DEF.findall(text)}
    previous_level = 0
    fence_open = None
    for number, line in enumerate(lines, 1):
        match = FENCE.match(line)
        if match:
            fence_open = None if fence_open and match.group(1) == fence_open[0] else (fence_open or (match.group(1), number))
    if fence_open:
        problems.append((fence_open[1], 'code fence never closed'))

    for number, line in strip_code(lines):
        heading = HEADING.match(line)
        if heading:
            level = len(heading.group(1))
            if previous_level and level > previous_level + 1:
                problems.append((number, f'heading skips a level (h{previous_level} to h{level})'))
            previous_level = level
        if SECTION_NUMBER.search(line):
            problems.append((number, 'bare section number (use a link naming the heading)'))
        if not links:
            continue
        for image, _, target in INLINE_LINK.findall(line):
            check_target(path, target, problems, number, check_external)
        for target in HTML_SRC.findall(line):
            check_target(path, target, problems, number, check_external)
        for label, ref in REF_LINK.findall(line):
            key = (ref or label).lower()
            if key not in definitions:
                problems.append((number, f'undefined reference: [{label}][{ref}]'))
    for name, target in REF_DEF.findall(text) if links else ():
        check_target(path, target, problems, text[:text.find(f'[{name}]:')].count('\n') + 1, check_external)
    return problems


def markdown_files(targets):
    for target in targets:
        target = Path(target)
        if target.is_file():
            yield target.resolve()
            continue
        for root, dirs, files in os.walk(target):
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
            for name in sorted(files):
                if name.endswith('.md'):
                    yield (Path(root) / name).resolve()


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('targets', nargs='*', default=['.'])
    parser.add_argument('--external', action='store_true', help='also check http(s) links (network)')
    parser.add_argument('--quiet', action='store_true', help='print only problems and the summary')
    args = parser.parse_args()

    found = list(dict.fromkeys(markdown_files(args.targets)))
    files = [(path, exemption(path)) for path in found]
    files = [(path, rule) for path, rule in files if rule != 'skip']
    skipped = len(found) - len(files)
    total = 0
    for path, rule in files:
        problems = check_file(path, args.external, links=rule != 'no-links')
        total += len(problems)
        shown = os.path.relpath(path)
        for number, message in sorted(problems):
            print(f'{shown}:{number}: {message}')
    print(f'lint-markdown: {len(files)} file(s), {total} problem(s)' +
          (f', {skipped} skipped by {EXEMPTIONS}' if skipped else ''))
    return 1 if total else 0


if __name__ == '__main__':
    sys.exit(main())
