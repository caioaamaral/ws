"""ws.claude.sessions.Session: its header read through the header cache, the same fields as reading the transcript,
and a renamed session's new name in the next run."""
import json

import pytest

from ws.claude import headers, sessions


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    monkeypatch.setenv('XDG_CACHE_HOME', str(tmp_path / 'cache'))
    headers.use(None)
    yield tmp_path / 'home'
    headers.use(None)


def write(path, *records):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a') as stream:
        stream.writelines(json.dumps(r) + '\n' for r in records)


def test_scan_header_sets_the_header_fields(home):
    path = home / '.claude' / 'projects' / '-w' / 'abc.jsonl'
    write(path, {'type': 'summary'}, {'type': 'user', 'uuid': 'u1', 'cwd': '/w', 'timestamp': 't0'},
          {'type': 'custom-title', 'customTitle': 'ws:topic'})
    session = sessions.Session(path).scan_header()
    assert (session.id, session.name, session.first_uuid, session.cwd, session.started) == \
        ('abc', 'ws:topic', 'u1', '/w', 't0')


def test_a_renamed_session_shows_its_new_name_in_the_next_run(home):
    path = home / '.claude' / 'projects' / '-w' / 'abc.jsonl'
    write(path, {'type': 'user', 'uuid': 'u1', 'cwd': '/w', 'timestamp': 't0'},
          {'type': 'custom-title', 'customTitle': 'ws:old'})
    assert sessions.Session(path).scan_header().name == 'ws:old'
    headers.cache().save()
    headers.use(None)
    write(path, {'type': 'custom-title', 'customTitle': 'ws:new'})
    session = sessions.Session(path).scan_header()
    assert (session.name, session.first_uuid) == ('ws:new', 'u1')


def test_a_transcript_without_messages_has_an_empty_header(home):
    path = home / '.claude' / 'projects' / '-w' / 'empty.jsonl'
    path.parent.mkdir(parents=True)
    path.write_text('')
    session = sessions.Session(path).scan_header()
    assert (session.name, session.first_uuid, session.cwd, session.started) == (None, None, None, None)
