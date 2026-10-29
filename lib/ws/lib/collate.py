"""The order `sort` and the shell's globs give: the locale's collation (LC_ALL, else LC_COLLATE, else LANG).

The bash commands listed files through `find | sort` and `*`, whose order follows the locale: en_US.UTF-8 sorts
`.claude/` among the c's, C and C.UTF-8 by code point. The ports keep the order the bash gave the same user.
"""
from __future__ import annotations

import locale
from typing import Callable, Mapping


def locale_name(environ: Mapping[str, str]) -> str:
    """The collation locale an environment asks for, as the C library reads it; `C` when none."""
    for variable in ('LC_ALL', 'LC_COLLATE', 'LANG'):
        if environ.get(variable):
            return environ[variable]
    return 'C'


def key(environ: Mapping[str, str]) -> Callable[[str], str]:
    """A sort key for strings in the environment's collation; code point order when the locale is C, C.UTF-8, or
    one this machine does not have (as the C library falls back to C)."""
    name = locale_name(environ)
    if name in ('C', 'POSIX') or name.startswith(('C.', 'POSIX.')):
        return str
    try:
        locale.setlocale(locale.LC_COLLATE, name)
    except locale.Error:
        locale.setlocale(locale.LC_COLLATE, 'C')
        return str
    return locale.strxfrm


def sort(items, environ: Mapping[str, str]) -> list[str]:
    return sorted(items, key=key(environ))
