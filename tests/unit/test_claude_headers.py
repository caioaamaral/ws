"""ws.claude.headers: the transcripts' headers kept between runs in $XDG_CACHE_HOME/ws/headers.json (a hit, a stale
entry, a grown transcript read from where its entry stopped, a broken or unwritable cache, two runs writing it)."""
import json
import os
from pathlib import Path

import pytest

from ws.claude import headers


def record(kind: str, uuid: str, cwd: str = '/w', timestamp: str = '2026-12-15T10:00:00Z') -> str:
    return json.dumps({'type': kind, 'uuid': uuid, 'cwd': cwd, 'timestamp': timestamp}) + '\n'


def title(name: str) -> str:
    return json.dumps({'type': 'custom-title', 'customTitle': name}) + '\n'


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A HOME and XDG_CACHE_HOME in tmp_path, and a fresh cache for the spec (none of the machine's)."""
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    monkeypatch.setenv('XDG_CACHE_HOME', str(tmp_path / 'cache'))
    headers.use(None)
    yield tmp_path / 'home'
    headers.use(None)


def transcript(home: Path, text: str, name: str = 's1') -> Path:
    path = home / '.claude' / 'projects' / '-w' / f'{name}.jsonl'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def scan(path: Path) -> dict:
    stat = path.stat()
    return headers.scan(path, stat.st_mtime_ns, stat.st_size)


def next_run() -> None:
    """End this run (its cache written, as at exit) and start another."""
    headers.cache().save()
    headers.use(None)


def forbid_reads(monkeypatch) -> None:
    def read_header(*args):
        raise AssertionError('the transcript was read')
    monkeypatch.setattr(headers, 'read_header', read_header)


def test_the_cache_folder_comes_from_xdg_cache_home(home, tmp_path):
    assert headers.cache().file == tmp_path / 'cache' / 'ws' / 'headers.json'


def test_without_xdg_cache_home_it_is_under_home(home, monkeypatch):
    monkeypatch.delenv('XDG_CACHE_HOME')
    headers.use(None)
    assert headers.cache().file == home / '.cache' / 'ws' / 'headers.json'


def test_a_miss_reads_the_transcript_and_the_next_run_does_not(home, monkeypatch):
    path = transcript(home, title('ws:one') + record('user', 'u1', '/w/a'))
    first = scan(path)
    assert (first['name'], first['first_uuid'], first['cwd'], first['started']) == \
        ('ws:one', 'u1', '/w/a', '2026-12-15T10:00:00Z')
    next_run()
    forbid_reads(monkeypatch)
    assert scan(path)['name'] == 'ws:one'


def test_the_file_is_written_once_at_the_end_of_the_run(home):
    path = transcript(home, record('user', 'u1'))
    scan(path)
    assert not headers.cache().file.exists()
    headers.cache().save()
    entries = json.loads(headers.cache().file.read_text())['entries']
    assert entries[str(path)]['first_uuid'] == 'u1'


def test_a_renamed_transcript_shows_its_new_name(home):
    """a3: a rename appends a customTitle record, so the entry's mtime and size are stale."""
    path = transcript(home, title('ws:old') + record('user', 'u1'))
    assert scan(path)['name'] == 'ws:old'
    next_run()
    with path.open('a') as stream:
        stream.write(record('assistant', 'u2') + title('ws:new'))
    assert scan(path)['name'] == 'ws:new'
    next_run()
    assert scan(path)['name'] == 'ws:new'


def test_a_grown_transcript_is_read_from_where_its_entry_stopped(home, monkeypatch):
    head = record('user', 'u1', '/w/a')
    path = transcript(home, head)
    scan(path)
    next_run()
    with path.open('a') as stream:
        stream.write(title('ws:later'))
    offsets = []
    read_header = headers.read_header
    monkeypatch.setattr(headers, 'read_header', lambda p, start, offset: offsets.append(offset)
                        or read_header(p, start, offset))
    header = scan(path)
    assert offsets == [len(head)]
    assert (header['name'], header['first_uuid'], header['cwd']) == ('ws:later', 'u1', '/w/a')


def test_a_rewritten_transcript_is_read_whole(home):
    path = transcript(home, title('ws:long-name-first') + record('user', 'u1'))
    scan(path)
    next_run()
    path.write_text(record('user', 'u9'))
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 10 ** 9))
    header = scan(path)
    assert (header['name'], header['first_uuid']) == (None, 'u9')


def test_a_line_being_written_is_read_again_once_whole(home):
    whole = record('user', 'u1')
    path = transcript(home, whole + title('ws:na')[:-12])
    assert scan(path)['offset'] == len(whole)
    next_run()
    path.write_text(whole + title('ws:named'))
    assert scan(path)['name'] == 'ws:named'


@pytest.mark.parametrize('text', ['{not json', '[]', '{"version": 0, "entries": {}}', '{"version": 1}'])
def test_a_broken_cache_file_is_a_miss(home, text):
    path = transcript(home, title('ws:one') + record('user', 'u1'))
    file = headers.cache().file
    file.parent.mkdir(parents=True)
    file.write_text(text)
    assert scan(path)['name'] == 'ws:one'
    headers.cache().save()
    assert json.loads(file.read_text())['version'] == headers.VERSION


def test_an_entry_of_another_shape_is_a_miss(home):
    path = transcript(home, title('ws:one') + record('user', 'u1'))
    file = headers.cache().file
    file.parent.mkdir(parents=True)
    file.write_text(json.dumps({'version': 1, 'entries': {str(path): 'nonsense'}}))
    assert scan(path)['name'] == 'ws:one'


def test_a_cache_that_cannot_be_written_is_no_error(home, tmp_path):
    (tmp_path / 'cache').write_text('a file where the folder should be')
    path = transcript(home, record('user', 'u1'))
    assert scan(path)['first_uuid'] == 'u1'
    headers.cache().save()


def test_two_runs_keep_both_entries_and_drop_gone_transcripts(home):
    one, two, gone = (transcript(home, record('user', f'u{n}'), f's{n}') for n in (1, 2, 3))
    scan(gone)
    next_run()
    gone.unlink()
    first = headers.cache()
    scan(one)
    second = headers.Cache(first.file, first.projects)
    headers.use(second)
    scan(two)
    second.save()
    first.save()
    assert set(json.loads(first.file.read_text())['entries']) == {str(one), str(two)}


def test_a_transcript_outside_the_projects_is_not_cached(home, tmp_path):
    path = tmp_path / 'elsewhere' / 's.jsonl'
    path.parent.mkdir()
    path.write_text(title('ws:x') + record('user', 'u1'))
    assert scan(path)['name'] == 'ws:x'
    headers.cache().save()
    assert not headers.cache().file.exists()
