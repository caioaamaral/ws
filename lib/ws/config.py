"""Config files in git's format, read and written without git.

`.ws/config`, `.ws/manifest`, the global `~/.config/ws/config` and the instance's roles are files in git's config
format. This module parses them itself, so `ws` needs no git to know where it is, and writes them back changing only
the lines of the key it sets.

What it reads: sections and subsections (`[role "plan"]`, and the old `[section.sub]`), names matched without case
(a subsection's with), values with quotes, backslash escapes and line continuations, `;` and `#` comments, a key given
several times, and git's booleans. An `[include]` or `[includeIf ...]` section is read as any other and never
followed, as `git config -f` reads a file (without `--includes`), which is how ws read its config files before.

What it writes: a key's new line with the name's case as given, a write through a link lands in the file it points
at, and a section left with no key and nothing else in it goes, as git does.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

TRUE = ('true', 'yes', 'on', '1')
FALSE = ('false', 'no', 'off', '0', '')

_SECTION_NAME = re.compile(r'[A-Za-z0-9.-]+\Z')
_KEY_NAME = re.compile(r'[A-Za-z][A-Za-z0-9-]*\Z')


class ConfigError(Exception):
    """A config file this module cannot read the way git would, or a request git would refuse."""

    def __init__(self, message: str, code: int = 1):
        super().__init__(message)
        self.code = code


class Entry:
    """One `key = value` of a file: its canonical name, its value (None for a bare `key`), its first and last line in
    the file's lines (a value continued with a backslash spans several), and the column it starts at: 0, or where it
    follows its section header on the header's line (`[a] b = 1`)."""

    __slots__ = ('name', 'value', 'first', 'last', 'column')

    def __init__(self, name: str, value: str | None, first: int, last: int, column: int = 0):
        self.name, self.value, self.first, self.last, self.column = name, value, first, last, column


class Section:
    """A `[section "sub"]` header: its canonical prefix (`role.plan`), its line, the entries under it."""

    __slots__ = ('prefix', 'line', 'entries')

    def __init__(self, prefix: str, line: int):
        self.prefix, self.line = prefix, line
        self.entries: list[Entry] = []


def split_name(name: str) -> tuple[str, str | None, str]:
    """`role.plan.path` -> ('role', 'plan', 'path'); `ws.search` -> ('ws', None, 'search'). Raises ConfigError."""
    if '.' not in name:
        raise ConfigError(f'key does not contain a section: {name}')
    section, _, rest = name.partition('.')
    subsection, dot, key = rest.rpartition('.')
    if not section or not key or not _SECTION_NAME.match(section) or '.' in section:
        raise ConfigError(f'invalid key: {name}')
    if not _KEY_NAME.match(key):
        raise ConfigError(f'invalid key: {name}')
    return section, (subsection if dot else None), key


def canonical(name: str) -> str:
    """The name as git compares it: section and key in lower case, the subsection as written."""
    section, subsection, key = split_name(name)
    middle = f'.{subsection}' if subsection is not None else ''
    return f'{section.lower()}{middle}.{key.lower()}'


def to_bool(value: str | None) -> bool:
    """A value read as git reads a boolean: a bare key is true. Raises ValueError on anything else."""
    if value is None:
        return True
    lowered = value.strip().lower()
    if lowered in TRUE:
        return True
    if lowered in FALSE:
        return False
    raise ValueError(f'not a boolean: {value!r}')


def _parse_header(text: str, where: str) -> tuple[str, int]:
    """Parse `[section]` or `[section "sub"]` at the start of text: (canonical prefix, characters used)."""
    match = re.match(r'\[([A-Za-z0-9.-]+)(?:\s+"((?:[^"\\\n]|\\.)*)")?\]', text)
    if not match:
        raise ConfigError(f'bad section header at {where}')
    section, quoted = match.group(1), match.group(2)
    if quoted is not None:
        if '.' in section:
            raise ConfigError(f'bad section header at {where}')
        subsection = re.sub(r'\\(.)', r'\1', quoted)
        prefix = f'{section.lower()}.{subsection}'
    elif '.' in section:  # the old form [section.sub], whose subsection git lowercases
        prefix = section.lower()
    else:
        prefix = section.lower()
    return prefix, match.end()


_ESCAPES = {'n': '\n', 't': '\t', 'b': '\b', '"': '"', '\\': '\\'}


def _parse_value(lines: list[str], index: int, start: int, where) -> tuple[str, int]:
    """The value starting at lines[index][start:], following backslash continuations: (value, last line index)."""
    out: list[str] = []
    pending = ''  # whitespace seen outside quotes, kept as spaces only if more value follows
    quoted = False
    started = False  # git counts the whitespace only once the value has a character
    line = lines[index]
    i = start
    while True:
        if i >= len(line) or line[i] == '\n':
            if quoted:
                raise ConfigError(f'unterminated quote at {where(index)}')
            return ''.join(out), index
        char = line[i]
        if char == '\\':
            nxt = line[i + 1] if i + 1 < len(line) else '\n'
            if nxt == '\n':  # continuation
                index += 1
                if index >= len(lines):
                    return ''.join(out), index - 1
                line, i = lines[index], 0
                continue
            if nxt not in _ESCAPES:
                raise ConfigError(f'bad escape \\{nxt} at {where(index)}')
            out.append(pending + _ESCAPES[nxt])
            pending, started = '', True
            i += 2
            continue
        if char == '"':
            out.append(pending)
            pending = ''
            quoted = not quoted
            i += 1
            continue
        if not quoted and char in ';#':
            return ''.join(out), index
        if not quoted and char in ' \t':
            if started:
                pending += ' '
            i += 1
            continue
        out.append(pending + char)
        pending, started = '', True
        i += 1


def parse(text: str, path: str = '<config>') -> tuple[list[str], list[Section]]:
    """The file's lines and its sections, each with its entries in order."""
    lines = text.splitlines(keepends=True)
    sections: list[Section] = []
    current: Section | None = None

    def where(index: int) -> str:
        return f'{path}:{index + 1}'

    def key_at(index: int, column: int, inline: bool = False) -> int:
        """The key starting at lines[index][column:] (after its section header when inline); returns the index of
        its last line."""
        text = lines[index][column:]
        match = re.match(r'([A-Za-z][A-Za-z0-9-]*)[ \t]*', text)
        if not match or current is None:
            raise ConfigError(f'bad config line {index + 1} in file {path}')
        key = match.group(1).lower()
        after = text[match.end():]
        if not after.strip() or after.lstrip()[0] in ';#':
            current.entries.append(Entry(f'{current.prefix}.{key}', None, index, index, column if inline else 0))
            return index
        if after[0] != '=':
            raise ConfigError(f'bad config line {index + 1} in file {path}')
        value, last = _parse_value(lines, index, column + match.end() + 1, where)
        current.entries.append(Entry(f'{current.prefix}.{key}', value, index, last, column if inline else 0))
        return last

    index = 0
    while index < len(lines):
        line = lines[index]
        offset = len(line) - len(line.lstrip(' \t'))
        if index == 0 and line[offset:].startswith('\ufeff'):
            offset += 1
        stripped = line[offset:]
        if not stripped.strip() or stripped[0] in ';#':
            index += 1
            continue
        if stripped[0] == '[':
            prefix, used = _parse_header(stripped, where(index))
            current = Section(prefix, index)
            sections.append(current)
            rest = stripped[used:]
            column = offset + used + len(rest) - len(rest.lstrip(' \t'))
            if rest.strip() and rest.lstrip(' \t')[0] not in ';#':
                index = key_at(index, column, inline=True)  # git's `[section] key = value` on one line
            index += 1
            continue
        index = key_at(index, offset) + 1
    return lines, sections


def quote(value: str) -> str:
    """A value as git writes it: quoted when it starts or ends with a space or holds a comment sign."""
    escaped = value.replace('\\', '\\\\').replace('"', '\\"').replace('\n', '\\n').replace('\t', '\\t')
    if escaped != escaped.strip() or ';' in escaped or '#' in escaped:
        return f'"{escaped}"'
    return escaped


def header(prefix: str) -> str:
    section, _, subsection = prefix.partition('.')
    if not subsection:
        return f'[{section}]\n'
    sub = subsection.replace('\\', '\\\\').replace('"', '\\"')
    return f'[{section} "{sub}"]\n'


class ConfigFile:
    """One config file, read once. A missing file reads as empty; writing creates it and its folder.

    strict=False is for a search across many files (`ws ls`): a file that cannot be read or parsed reads as empty,
    with the reason in `error`, and every write to it raises that error rather than replace what is there."""

    def __init__(self, path: str | os.PathLike, strict: bool = True):
        self.path = Path(path)
        self.strict = strict
        self._load()

    def _load(self) -> None:
        self.error: ConfigError | None = None
        try:
            try:
                text = self.path.read_text(encoding='utf-8')
            except FileNotFoundError:
                text = ''
            except (OSError, UnicodeDecodeError) as error:
                raise ConfigError(f'cannot read {self.path}: {getattr(error, "strerror", None) or error}') from error
            self._lines, self._sections = parse(text, str(self.path))
        except ConfigError as error:
            if self.strict:
                raise
            self.error = error
            self._lines, self._sections = [], []

    @property
    def exists(self) -> bool:
        return self.path.is_file()

    def entries(self) -> list[Entry]:
        return [entry for section in self._sections for entry in section.entries]

    def items(self) -> list[tuple[str, str | None]]:
        """Every (name, value) in file order, as `git config --list` gives them."""
        return [(entry.name, entry.value) for entry in self.entries()]

    def get_all(self, name: str) -> list[str | None]:
        wanted = canonical(name)
        return [entry.value for entry in self.entries() if entry.name == wanted]

    def get(self, name: str, default: str | None = None) -> str | None:
        """The last value of a key, as `git config --get`; default when it is missing."""
        values = self.get_all(name)
        if not values:
            return default
        value = values[-1]
        return 'true' if value is None else value

    def get_bool(self, name: str, default: bool = False) -> bool:
        values = self.get_all(name)
        return to_bool(values[-1]) if values else default

    def get_regexp(self, pattern: str) -> list[tuple[str, str | None]]:
        regex = re.compile(pattern)
        return [(name, value) for name, value in self.items() if regex.search(name)]

    def subsections(self, section: str) -> list[str]:
        """The subsections of a section, in order and once each: `workspace` -> ['robots-sim', ...]."""
        seen: dict[str, None] = {}
        lowered = section.lower()
        for entry_section in self._sections:
            base, dot, sub = entry_section.prefix.partition('.')
            if base == lowered and dot:
                seen.setdefault(sub)
        return list(seen)

    # --- writing ---------------------------------------------------------------------------------------------------

    def _write(self, lines: list[str]) -> None:
        if self.error is not None:
            raise self.error
        path = Path(os.path.realpath(self.path))  # through a link, as git does: the link stays a link
        path.parent.mkdir(parents=True, exist_ok=True)
        text = ''.join(lines)
        tmp = path.with_name(f'.{path.name}.{os.getpid()}.tmp')
        tmp.write_text(text, encoding='utf-8')
        if path.exists():
            os.chmod(tmp, path.stat().st_mode & 0o7777)
        os.replace(tmp, path)
        self._load()

    def _line(self, name: str, value: str) -> str:
        return f'\t{name.rsplit(".", 1)[1]} = {quote(value)}\n'

    def _head(self, entry: Entry) -> list[str]:
        """What stays of an entry's first line when the entry goes: the section header it follows, if any."""
        return [self._lines[entry.first][:entry.column].rstrip(' \t') + '\n'] if entry.column else []

    def set(self, name: str, value: str) -> None:
        """Set a key: replaces its one line, else adds it. Refuses a key with several values, as git does."""
        wanted = canonical(name)
        found = [entry for entry in self.entries() if entry.name == wanted]
        if len(found) > 1:
            raise ConfigError(f'warning: {name} has multiple values\n'
                              'error: cannot overwrite multiple values with a single value\n'
                              f'       Use a regexp, --add or --replace-all to change {name}.', code=5)
        if found:
            entry = found[0]
            lines = (self._lines[:entry.first] + self._head(entry) + [self._line(name, value)]
                     + self._lines[entry.last + 1:])
            self._write(lines)
            return
        self.add(name, value)

    def add(self, name: str, value: str) -> None:
        """Add a value to a key, after the last line of its section; a new section at the end when there is none."""
        wanted = canonical(name)
        prefix = wanted.rsplit('.', 1)[0]
        lines = list(self._lines)
        sections = [section for section in self._sections if section.prefix == prefix]
        if sections:
            section = sections[-1]
            end = section.entries[-1].last + 1 if section.entries else section.line + 1
            if not lines[end - 1].endswith('\n'):
                lines[end - 1] += '\n'
            lines.insert(end, self._line(name, value))
        else:
            if lines and not lines[-1].endswith('\n'):
                lines[-1] += '\n'
            lines += [header(prefix), self._line(name, value)]
        self._write(lines)

    def unset(self, name: str, value_regex: str | None = None, every: bool = False) -> int:
        """Remove a key's line (every one with every=True), those whose value matches value_regex if given.
        Returns how many went; raises ConfigError (code 5) for none, or for several without every."""
        wanted = canonical(name)
        found = [entry for entry in self.entries() if entry.name == wanted]
        if value_regex is not None:
            regex = re.compile(value_regex)
            found = [entry for entry in found if regex.search(entry.value or '')]
        if not found:
            raise ConfigError(f'no such key: {name}', code=5)
        if len(found) > 1 and not every:
            raise ConfigError(f'warning: {name} has multiple values', code=5)
        drop = {index for entry in found for index in range(entry.first, entry.last + 1)}
        keep = {entry.first: self._head(entry) for entry in found if entry.column}
        for section in self._sections:  # a section left with no key and nothing else goes, as git does
            if section.entries and all(entry in found for entry in section.entries):
                end = next((other.line for other in self._sections if other.line > section.line), len(self._lines))
                if all(index in drop or not self._lines[index].strip() for index in range(section.line + 1, end)):
                    drop.add(section.line)
                    keep.pop(section.line, None)
        lines = []
        for index, line in enumerate(self._lines):
            if index in keep:
                lines += keep[index]
            elif index not in drop:
                lines.append(line)
        self._write(lines)
        return len(found)

    def remove_section(self, prefix: str) -> int:
        """Remove each `[section "sub"]` named prefix (`package.tool`), with every line up to the next header
        (comments too), as `git config --remove-section` does. Returns how many went; ConfigError (code 128) for
        none."""
        wanted = canonical(f'{prefix}.key').rsplit('.', 1)[0]
        drop: set[int] = set()
        for index, section in enumerate(self._sections):
            if section.prefix != wanted:
                continue
            end = next((other.line for other in self._sections[index + 1:] if other.line > section.line),
                       len(self._lines))
            drop.update(range(section.line, end))
        if not drop:
            raise ConfigError(f'no such section: {prefix}', code=128)
        removed = sum(1 for section in self._sections if section.prefix == wanted)
        self._write([line for index, line in enumerate(self._lines) if index not in drop])
        return removed
