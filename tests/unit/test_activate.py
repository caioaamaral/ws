"""ws.commands.activate: bash's quoting, the saved environment (the bash's file format), the start file."""
import os
import signal
import subprocess

import pytest

from ws.commands import activate
from ws.context import Context

SAMPLES = ['', 'plain', 'a b', "it's", '~x', 'a~', 'a=~b', 'a:~b', '#x', 'a#b', 'tab\there', 'line\nbreak',
           'esc\x1bape', 'ctrl\x01', 'é', 'é\x01', '\\', "'\\'\a\b\f\r\v", '/home/x/my space/env.sh',
           ''.join(chr(code) for code in range(32, 127))]


def describe_bash_quote():
    @pytest.mark.parametrize('text', SAMPLES + [chr(code) for code in range(32, 127)])
    def it_quotes_as_bash_printf_q_does(text):
        bash = subprocess.run(['bash', '-c', 'printf %q "$1"', 'q', text], capture_output=True, text=True,
                              env={'PATH': '/usr/bin:/bin', 'LC_ALL': 'C.UTF-8'}, check=True).stdout
        assert activate.bash_quote(text) == bash


def context(tmp_path, **environ):
    env = {'HOME': str(tmp_path), 'PATH': '/usr/bin:/bin', **environ}
    return Context.from_environ(env, tool=tmp_path / 'tool')


def describe_the_saved_environment():
    def it_saves_once_a_file_of_mode_600_without_the_shells_own_variables(tmp_path):
        env = {'HOME': '/h', 'MULTI': 'a\nb', 'SHLVL': '2', 'PWD': '/x', '_': 'y', 'WS_BASE_RESTORED': '1',
               'XDG_RUNTIME_DIR': str(tmp_path)}
        activate.save_base_environment(env)
        path = env['WS_BASE_ENV']
        assert os.path.dirname(path) == str(tmp_path) and os.path.basename(path).startswith('ws-base-env.')
        assert os.stat(path).st_mode & 0o777 == 0o600
        assert open(path, 'rb').read() == b'HOME=/h\0MULTI=a\nb\0XDG_RUNTIME_DIR=' + bytes(tmp_path) + b'\0'
        assert 'WS_BASE_RESTORED' not in env
        again = dict(env)
        activate.save_base_environment(again)
        assert again['WS_BASE_ENV'] == path and len(list(tmp_path.glob('ws-base-env.*'))) == 1

    def it_reads_the_file_the_bash_wrote(tmp_path):
        path = tmp_path / 'saved'
        path.write_bytes(b'A=1\0B=x=y\0C=two\nlines\0')
        assert activate.read_base_environment(str(path)) == {'A': '1', 'B': 'x=y', 'C': 'two\nlines'}

    def it_starts_from_the_saved_one_in_an_activated_shell(tmp_path):
        saved = tmp_path / 'saved'
        saved.write_bytes(b'HOME=/h\0WS_TOOL=/old\0KEPT=1\0')
        env = activate.command_environment(context(tmp_path, WS_BASE_ENV=str(saved), LEAKED='1', SHLVL='4'))
        assert env == {'HOME': '/h', 'WS_TOOL': str(tmp_path / 'tool'), 'KEPT': '1', 'WS_BASE_ENV': str(saved),
                       'WS_BASE_RESTORED': '1', 'SHLVL': '4'}

    def it_keeps_the_callers_once_restored_or_without_a_file(tmp_path):
        saved = tmp_path / 'saved'
        saved.write_bytes(b'HOME=/h\0')
        for environ in ({'WS_BASE_ENV': str(saved), 'WS_BASE_RESTORED': '1'}, {'WS_BASE_ENV': str(tmp_path / 'no')}):
            env = activate.command_environment(context(tmp_path, LEAKED='1', **environ))
            assert env['LEAKED'] == '1' and env['WS_TOOL'] == str(tmp_path / 'tool')
            assert env['WS_HOME'] == str(tmp_path / 'ws') and env['WS_COMMAND'] == 'activate'


def describe_the_start_file():
    def it_quotes_each_value_once(tmp_path):
        text = activate.start_file('/run/rc', '/w/@name@ x', '@root@', '/t/bin/ws', go_root=True)
        assert 'WS_ACTIVE=/w/@name@\\ x WS_ROOT=/w/@name@\\ x WS_NAME=@root@\n' in text
        assert text.endswith('cd /w/@name@\\ x\ntrue\n')
        assert activate.wcd_function() in text and '@' not in text.replace('"$@"', '').replace('${@:2}', '').replace(
            '@name@', '').replace('@root@', '')

    def it_goes_to_the_root_only_when_asked(tmp_path):
        assert '\ncd ' not in activate.start_file('/run/rc', '/w', 'w', '/t/bin/ws', go_root=False)


def describe_the_exec():
    def it_gives_the_shell_sigpipe_back_before_the_exec(instance, monkeypatch, tmp_path):
        calls = []
        monkeypatch.setattr(signal, 'signal', lambda number, handler: calls.append((number, handler)))

        def execvpe(file, argv, environ):
            calls.append('exec')
            raise SystemExit(0)
        monkeypatch.setattr(os, 'execvpe', execvpe)
        with pytest.raises(SystemExit):
            activate.main(instance.context(XDG_RUNTIME_DIR=str(tmp_path)), ['renderer'])
        assert calls == [(signal.SIGPIPE, signal.SIG_DFL), 'exec']
