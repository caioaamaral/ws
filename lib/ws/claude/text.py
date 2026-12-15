"""How ws claude writes times, sizes and states: colours on a terminal, ISO times in UTC, ages.

Every time comes from time.time(), so a spec stops the clock with one patch.
"""
from __future__ import annotations

import datetime as dt
import re
import time

# Set by ws.claude.cli from its stdout: colours only on a terminal.
TTY = False


def style(text: str, code: str) -> str:
    return f'\033[{code}m{text}\033[0m' if TTY else text


def bold(text: str) -> str:
    return style(text, '1')


def dim(text: str) -> str:
    return style(text, '2')


def plain(text: str) -> str:
    return re.sub(r'\033\[[0-9;]*m', '', text)


def color_state(state: str) -> str:
    return style(state, {'running': '32', 'idle': '32', 'active': '33', 'stale': '2', 'done': '36', 'never': '33'}.get(
        state.split()[0], '0'))


def tokens(chars: int) -> str:
    count = chars / 4
    return f'{count / 1000:.1f}k tok' if count >= 1000 else f'{int(count)} tok'


def ago(timestamp: float) -> str:
    seconds = time.time() - timestamp
    if seconds < 3600:
        return f'{int(seconds // 60)}m ago'
    if seconds < 86400:
        return f'{int(seconds // 3600)}h ago'
    return f'{int(seconds // 86400)}d ago'


def iso(timestamp: float | None) -> str | None:
    """An epoch time (seconds) as ISO 8601 in UTC, e.g. 2026-10-11T14:02:11Z; None stays None."""
    if timestamp is None:
        return None
    return dt.datetime.fromtimestamp(timestamp, dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def now_iso() -> str:
    return iso(time.time())


def local_now() -> str:
    """The local time as the registry writes it: 2026-10-11T16:02:11."""
    return dt.datetime.fromtimestamp(time.time()).isoformat(timespec='seconds')


def today() -> str:
    return dt.datetime.fromtimestamp(time.time()).date().isoformat()


def local_iso(text: str | None) -> str | None:
    """A local time as the registry writes it (2026-10-11T16:02:11) in UTC ISO; None when it does not parse."""
    try:
        return iso(dt.datetime.fromisoformat(text).timestamp())
    except (TypeError, ValueError):
        return None


def utc_seconds(text: str | None) -> float | None:
    try:
        return dt.datetime.strptime(text, '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=dt.timezone.utc).timestamp()
    except (TypeError, ValueError):
        return None


def first_line(text: str, width: int) -> str:
    """The first line of a text that is not blank, cut at `width` characters."""
    line = next((line.strip() for line in text.splitlines() if line.strip()), '')
    return line if len(line) <= width else line[:width - 1].rstrip() + '…'
