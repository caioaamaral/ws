"""The frontmatter of a markdown file: the `key: value` lines between its first two `---` lines.

Only what ws writes and the hand-written files beside them use: plain strings, null, true and false, JSON lists and
quoted strings, and block lists (`key:` then `  - item` lines). Not a YAML parser.
"""
from __future__ import annotations

import json
import re


def value_text(value) -> str:
    """A frontmatter value: null, true/false, a JSON list, a plain string, or a JSON-quoted string when plain YAML
    would read it otherwise (': ', ' #', a leading special character, a newline, a word YAML takes for another type)."""
    if value is None:
        return 'null'
    if isinstance(value, bool):
        return 'true' if value else 'false'
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False)
    text = str(value)
    if (not text or text != text.strip() or ': ' in text or ' #' in text or '\n' in text or text[0] in '!&*?|>%@`"\'[]{},#-'
            or text.lower() in ('null', 'true', 'false', 'yes', 'no', '~') or re.fullmatch(r'[-+.\d]+', text)):
        return json.dumps(text, ensure_ascii=False)
    return text


def parse_value(text: str):
    text = text.strip()
    if text in ('', 'null', '~'):
        return None
    if text in ('true', 'false'):
        return text == 'true'
    if text[0] in '"[{':
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return text
    if text[0] == "'" and text.endswith("'") and len(text) > 1:
        return text[1:-1].replace("''", "'")
    return text


def read(text: str) -> tuple[dict, str]:
    """(fields, body) of a markdown file, the values read as value_text writes them; ({}, text) without a
    frontmatter."""
    lines = text.split('\n')
    if not lines or lines[0].strip() != '---':
        return {}, text
    for n, line in enumerate(lines[1:], 1):
        if line.strip() == '---':
            fields, block = {}, None
            for entry in lines[1:n]:
                key, colon, value = entry.partition(':')
                if block and entry.strip().startswith('- '):
                    # a block list, `key:` then `  - item` lines, as a hand-written frontmatter may have
                    fields[block] = (fields[block] or []) + [parse_value(entry.strip()[2:])]
                elif colon and key.strip() and not entry.startswith((' ', '\t')):
                    fields[key.strip()] = parse_value(value)
                    block = key.strip() if not value.strip() else None
            return fields, '\n'.join(lines[n + 1:])
    return {}, text


def write(fields: dict, body: str, order=()) -> str:
    """The file's text: the fields in `order` first, then the others as they came, then the body."""
    keys = [k for k in order if k in fields] + [k for k in fields if k not in order]
    head = '\n'.join(f'{key}: {value_text(fields[key])}' for key in keys)
    return f'---\n{head}\n---\n{body.lstrip(chr(10))}'
