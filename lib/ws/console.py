"""The one place that writes to the terminal.

The library logs through `logging.getLogger("ws.<module>")` and returns data; the CLI calls `setup` once, and the
commands print their results (tables, JSON, the text a hook hands Claude Code) on stdout with `out` and `table`.
Log records go to stderr: warnings in yellow and errors in red when stderr is a terminal and NO_COLOR is unset.
"""
from __future__ import annotations

import logging
import sys
from typing import Iterable, Sequence, TextIO

COLORS = {logging.WARNING: '33', logging.ERROR: '31', logging.CRITICAL: '31'}


def colored(stream: TextIO, environ) -> bool:
    return not environ.get('NO_COLOR') and hasattr(stream, 'isatty') and stream.isatty()


class Formatter(logging.Formatter):
    """`ws <command>: <message>` for warnings and errors, the message alone otherwise; coloured when asked."""

    def __init__(self, command: str, color: bool):
        super().__init__()
        self.command = command
        self.color = color

    def format(self, record: logging.LogRecord) -> str:
        message = record.getMessage()
        if record.levelno >= logging.WARNING and self.command:
            message = f'ws {self.command}: {message}'
        code = COLORS.get(record.levelno)
        if self.color and code:
            message = f'\033[{code}m{message}\033[0m'
        return message


def setup(command: str = '', verbosity: int = 0, stream: TextIO | None = None, environ=None) -> logging.Handler:
    """One handler on the `ws` logger for the whole run: -q (verbosity -1) shows errors only, -v (1) adds debug;
    environ is the context's (for `NO_COLOR`)."""
    stream = stream or sys.stderr
    level = {-1: logging.ERROR, 0: logging.INFO}.get(verbosity, logging.DEBUG)
    logger = logging.getLogger('ws')
    for old in list(logger.handlers):
        logger.removeHandler(old)
    handler = logging.StreamHandler(stream)
    handler.setFormatter(Formatter(command, colored(stream, environ or {})))
    logger.addHandler(handler)
    logger.setLevel(level)
    logger.propagate = False
    return handler


def out(*lines: str, stream: TextIO | None = None) -> None:
    """A command's result, one line each, on stdout."""
    stream = stream or sys.stdout
    for line in lines:
        stream.write(line + '\n')


def table(rows: Iterable[Sequence[str]]) -> list[str]:
    """Rows as aligned columns, two spaces between them, like `column -t`: every column padded but the last."""
    rows = [list(row) for row in rows]
    if not rows:
        return []
    widths = [max(len(row[i]) if i < len(row) else 0 for row in rows) for i in range(max(map(len, rows)))]
    lines = []
    for row in rows:
        cells = [cell.ljust(widths[i]) for i, cell in enumerate(row[:-1])] + row[-1:]
        lines.append('  '.join(cells))
    return lines
