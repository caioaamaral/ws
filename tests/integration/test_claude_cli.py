"""`ws claude` end to end in process, where the recorded cases cannot look: a broken global config, a broken
workspace in `list --all`, stdin read only once the arguments pass, and the environment Claude Code is started with."""
import io
import json
import os
from pathlib import Path

import pytest

import claude_world as world
from test_claude_recorded import stopped  # noqa: F401 (a fixture)
from ws import cli

RECORDED = Path(__file__).parent / 'recorded' / 'claude'
CASES = {case[0]: case for case in world.CASES}


@pytest.fixture
def paths(instance, stopped, monkeypatch):  # noqa: F811
    paths = world.build(instance.home)
    for key, value in {'HOME': str(instance.home), 'PATH': '/usr/bin:/bin', 'LANG': 'C.UTF-8',
                       'WS_TARGET': str(paths['root'])}.items():
        monkeypatch.setenv(key, value)
    monkeypatch.chdir(paths['root'])
    return paths


class NoStdin(io.StringIO):
    def read(self, *args):
        raise AssertionError('stdin read')


def run(monkeypatch, capsys, argv, stdin=''):
    monkeypatch.setattr('sys.stdin', stdin if isinstance(stdin, io.StringIO) else io.StringIO(stdin))
    code = cli.main(argv)
    out, err = capsys.readouterr()
    return code, out, err


@pytest.mark.parametrize('name', ['hook-peers-start', 'hook-peers-prompt', 'list-json-all', 'list-all'])
def test_a_global_config_that_does_not_parse_searches_the_default_folders(name, paths, instance, monkeypatch,
                                                                          capsys):
    _, argv, environ, stdin, _ = CASES[name]
    for key, value in environ.items():
        monkeypatch.delenv(key) if value == '' else monkeypatch.setenv(key, value)
    (instance.home / '.config' / 'ws').mkdir(parents=True)
    (instance.home / '.config' / 'ws' / 'config').write_text('[ws\n\tsearch = x\n')
    code, out, err = run(monkeypatch, capsys, ['claude', *argv], json.dumps(stdin) if stdin is not None else '')
    got = world.report(code, world.normalize(out, instance.home), world.normalize(err, instance.home), {})
    assert got == (RECORDED / f'{name}.txt').read_text()


def test_list_all_prints_the_workspaces_before_a_broken_one(paths, monkeypatch, capsys):
    monkeypatch.delenv('WS_TARGET')
    (paths['robots'] / '.claude' / 'sessions.json').write_text('{')
    monkeypatch.setattr('sys.stdin', io.StringIO(''))
    with pytest.raises(json.JSONDecodeError):
        cli.main(['claude', 'list', '--all'])
    assert '== renderer' in capsys.readouterr().out


@pytest.mark.parametrize('argv', [['fork', 'renderer', 't', 'do', 'it', '--prompt', '-'],
                                  ['request', 'nope', '-']])
def test_a_refusal_comes_before_reading_stdin(argv, paths, monkeypatch, capsys):
    code, out, err = run(monkeypatch, capsys, ['claude', *argv], NoStdin())
    assert code == 1 and err.startswith('ws claude: ')


def test_claude_code_starts_at_the_root_with_what_the_dispatcher_exported(paths, monkeypatch, capsys):
    started = {}
    monkeypatch.delenv('WS_TARGET')
    monkeypatch.setattr(os, 'chdir', lambda folder: started.update(cwd=Path(folder)))
    monkeypatch.setattr(os, 'execvpe', lambda file, argv, environ: started.update(argv=argv, environ=environ))
    code, out, err = run(monkeypatch, capsys, ['-C', str(paths['root']), 'claude', 'fork', 'renderer', 'env',
                                               '--prompt', 'go'])
    environ = started['environ']
    assert code == 0 and started['cwd'] == paths['root'] and started['argv'][0] == 'claude'
    assert (environ['WS_COMMAND'], environ['WS_TARGET'], environ['MCP_PROTOCOL_NEGOTIATION']) == \
        ('claude', str(paths['root']), 'legacy')
    assert Path(environ['WS_TOOL'], 'bin', 'ws').exists() and environ['WS_HOME'] == str(paths['root'].parent)
