"""A session's bounds and goal: the workspace paths it works in (globs relative to the root) and one line saying what
it is for. A fork declares them at `ws claude fork` (--goal, --paths, --handoff) or later with `ws claude scope`; by
default it gets its entrypoint's bounds: the whole workspace for <workspace>, the `paths:` of the package's rule for
<workspace>/<package>. Two running sessions whose bounds overlap are peers (ws.claude.peers).
"""
from __future__ import annotations

import os
import re
from pathlib import Path

from .place import Place

# The three ways to change bounds, named wherever a session is told to keep them current (issue ws 0003: a session
# that read `--paths` as "add" dropped its other bounds).
PATHS_OPTIONS = ('`--paths <glob>...` adds bounds, `--drop-paths <glob>...` removes some, `--set-paths <glob>...` '
                 'replaces them all')

# Bounds are semantic: the session derives them from its task, which it knows better than any default.
DECLARE = (
    'Declare them as soon as you know your task: `ws claude scope --goal "<one line>" --paths <glob>...` '
    '(globs relative to the workspace root; it defaults to this session). Bounds are the files that affect your '
    'goal: those you will edit, and those whose change by another session would break or invalidate your work '
    '(the package sources, its plan, rule, issues, the docs and decks it relies on). Keep them as narrow as the '
    'goal; widen them when the task grows: ' + PATHS_OPTIONS + '.')

DONE_NOTICE = ('Your goal is done (`ws claude scope --done`); set a new one with `ws claude scope --goal "<one line>"`, '
               f'or the user closes this session. Bounds: {PATHS_OPTIONS}.')


def rule_paths(path: Path) -> list[str]:
    """The `paths:` of a rule's frontmatter."""
    text = path.read_text()
    match = re.match(r'---\n(.*?)\n---\n', text, re.S)
    if not match:
        return []
    return re.findall(r'^\s*-\s*["\']?([^"\'\n]+)', match.group(1), re.M)


def entry_paths(entry: dict, root: Path) -> list[str]:
    if entry['scope'] == 'workspace':
        return ['**']
    rule = root / '.claude' / 'rules' / f'{entry["scope"]}.md'
    return (rule_paths(rule) if rule.exists() else []) or [f'src/{entry["scope"]}/**']


def of(place: Place, session_id: str, registry: dict) -> tuple[str | None, str | None, list[str], bool]:
    """(name, goal, paths, declared) of a session; unregistered sessions span the whole workspace."""
    fork = registry['forks'].get(session_id)
    if fork:
        entry = registry['entrypoints'].get(fork.get('entrypoint'))
        paths = fork.get('paths') or (entry_paths(entry, place.root) if entry else ['**'])
        return fork.get('name'), fork.get('goal'), paths, bool(fork.get('goal'))
    for name, entry in registry['entrypoints'].items():
        if entry['id'] == session_id:
            return name, f'entrypoint {name} (never worked in)', entry_paths(entry, place.root), True
    return None, None, ['**'], False


def declared_paths(session_id: str, registry: dict) -> bool:
    return bool(registry['forks'].get(session_id, {}).get('paths'))


def nag(place: Place, session_id: str, registry: dict) -> str | None:
    """One line while a session's goal or bounds are not declared, else None."""
    _, goal, paths, declared = of(place, session_id, registry)
    missing = [what for what, ok in (('goal', declared), ('bounds', declared_paths(session_id, registry)))
               if not ok]
    if not missing:
        return None
    return (f'Your {" and ".join(missing)} {"are" if len(missing) > 1 else "is"} not declared yet (bounds now '
            f'{", ".join(paths)}, inherited). ' + DECLARE)


def glob_prefix(pattern: str) -> list[str]:
    parts = []
    for part in pattern.strip('/').split('/'):
        if any(char in part for char in '*?['):
            break
        parts.append(part)
    return parts


def covers(a: list[str], b: list[str], nested=()) -> bool:
    """True when the glob prefix a holds b, unless b lies in a workspace nested below a (a list of path parts each):
    the instance's ** covers its own files, not those of the workspaces inside it."""
    return b[:len(a)] == a and not any(len(a) < len(n) <= len(b) and b[:len(n)] == n for n in nested)


def resolve(pattern: str) -> str:
    """An absolute bound with its fixed prefix resolved through links as far as it exists on disk, so ~/ws/doc/**
    and the folder that link points to compare equal; the rest, and a relative bound, stay as written."""
    if not pattern.startswith('/'):
        return pattern
    parts = pattern.strip('/').split('/')
    fixed = len(glob_prefix(pattern))
    head = os.path.realpath('/' + '/'.join(parts[:fixed]))
    return '/'.join([head.rstrip('/'), *parts[fixed:]]) if parts[fixed:] else head


def overlap(paths_a, paths_b, nested_a=(), nested_b=()) -> bool:
    """True when a bound of a and one of b share files, compared as written or with their prefixes resolved through
    links: a link of the outer workspace into a nested one is the outer one's file, its target the nested one's.
    nested_a and nested_b are the workspaces nested in each side's root (absolute bounds only), which that side's
    bounds leave out."""
    return overlap_forms(forms(paths_a), forms(paths_b), forms(nested_a), forms(nested_b))


def forms(paths) -> list[tuple[list[str], list[str]]]:
    """Each bound's glob prefix as written and resolved through links: what overlap compares. A caller that compares
    the same bounds many times (one list run) computes them once and calls overlap_forms."""
    return [(glob_prefix(str(p)), glob_prefix(resolve(str(p)))) for p in paths]


def overlap_forms(paths_a, paths_b, nested_a=(), nested_b=()) -> bool:
    """overlap, on bounds and nested workspaces already turned into their forms."""
    for a_forms in paths_a:
        for b_forms in paths_b:
            for form in (0, 1):
                a, b = a_forms[form], b_forms[form]
                if covers(a, b, [n[form] for n in nested_a]) or covers(b, a, [n[form] for n in nested_b]):
                    return True
    return False


def absolute(paths: list[str], root) -> list[str]:
    """Bounds as absolute globs, so bounds of two workspaces compare."""
    return [path if path.startswith('/') else f'{root}/{path}' for path in paths]
