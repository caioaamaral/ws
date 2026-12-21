"""The turn's last reply, and whether it ends on a question: read the same way by the stop hook (task-stop.py) and
the waits hook (task-wait.py). Only the standard library: a hook imports it on every event it handles.
"""
import json
import re


def last_reply(event):
    """The text of the turn's last reply: the event's own copy, else the transcript's last assistant message."""
    if isinstance(event.get('last_assistant_message'), str):
        return event['last_assistant_message']
    text = ''
    try:
        with open(event.get('transcript_path') or '', errors='ignore') as transcript:
            for line in transcript:
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                message = entry.get('message') if isinstance(entry, dict) else None
                if entry.get('type') != 'assistant' or not isinstance(message, dict):
                    continue
                content = message.get('content')
                parts = [content] if isinstance(content, str) else [
                    c.get('text', '') for c in content or [] if isinstance(c, dict) and c.get('type') == 'text']
                if any(p.strip() for p in parts):
                    text = '\n'.join(parts)
    except OSError:
        return ''
    return text


def last_prose_line(text):
    """The reply's last line of prose, stripped: code blocks, inline code and quotes left out; '' when none."""
    lines, fence = [], None
    for line in text.splitlines():
        mark = re.match(r'\s*(`{3,}|~{3,})', line)
        if fence:
            if mark and mark.group(1)[0] == fence[0] and len(mark.group(1)) >= len(fence):
                fence = None
            continue
        if mark:
            fence = mark.group(1)
            continue
        if re.match(r'\s*>', line):
            continue
        lines.append(re.sub(r'(`+).*?\1', '', line))
    prose = [line.strip() for line in lines if line.strip()]
    return prose[-1] if prose else ''


def ends_on_question(text):
    """Whether the reply's last line of prose ends with a question mark."""
    return last_prose_line(text).rstrip('*_)"\'” ').endswith(('?', '？'))
