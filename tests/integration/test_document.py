"""ws document end to end in process (`ws.cli.main`), on the made-up instance: help, mv's report, the refusals."""
from pathlib import Path

from ws import cli

RECORDED = Path(__file__).parent / 'recorded'


def run(instance, monkeypatch, capsys, *args, **environ):
    monkeypatch.setenv('HOME', str(instance.home))
    monkeypatch.setenv('PATH', '/usr/bin:/bin')
    for name, value in environ.items():
        monkeypatch.setenv(name, value)
    code = cli.main(list(args))
    out, err = capsys.readouterr()
    return code, out, err


def describe_help():
    def it_prints_what_the_script_printed(instance, monkeypatch, capsys):
        assert run(instance, monkeypatch, capsys, 'document', '--help') == (
            0, (RECORDED / 'document-help.txt').read_text(), '')

    def it_exits_2_with_no_command(instance, monkeypatch, capsys):
        assert run(instance, monkeypatch, capsys, 'document')[0] == 2


def describe_mv():
    def it_reports_the_move_and_the_files_whose_links_changed(instance, monkeypatch, capsys):
        (instance.renderer / 'plans').mkdir()
        (instance.renderer / 'plans' / 'p.md').write_text('# p\n')
        (instance.renderer / 'notes.trailer.md').write_text('[p](plans/p.md)\n')
        code, out, _ = run(instance, monkeypatch, capsys, 'document', 'mv', str(instance.renderer / 'plans' / 'p.md'),
                           str(instance.renderer / 'archived') + '/')
        assert code == 0 and out == (
            'moved ~/ws/renderer/plans/p.md -> ~/ws/renderer/archived/p.md\n'
            '  links: ~/ws/renderer/notes.trailer.md\n'
            'trackable files whose links changed, to record with mdtrack commit:\n'
            '  ~/ws/renderer/notes.trailer.md\n')

    def it_prints_and_changes_nothing_on_a_dry_run(instance, monkeypatch, capsys):
        (instance.renderer / 'p.md').write_text('# p\n')
        code, out, _ = run(instance, monkeypatch, capsys, 'document', 'mv', '-n', str(instance.renderer / 'p.md'),
                           str(instance.renderer / 'q.md'))
        assert code == 0 and out.startswith('would move ') and (instance.renderer / 'p.md').exists()

    def it_says_what_is_wrong_in_one_line(instance, monkeypatch, capsys):
        assert run(instance, monkeypatch, capsys, 'document', 'mv', 'a') == (
            1, '', 'ws document: usage: ws document mv [-n] <old> <new>\n')
        assert run(instance, monkeypatch, capsys, 'document', 'frob') == (
            1, '', "ws document: unknown command 'frob' (write, mv, roles)\n")


def describe_write():
    def it_needs_a_workspace(instance, monkeypatch, capsys):
        assert run(instance, monkeypatch, capsys, 'document', 'write', 'plan', 'x') == (
            1, '', 'ws document: no active workspace (ws activate <name>, or ws -C <name> document write ...)\n')


def roles_setup(instance, enabled=True):
    """Two roles, a fake mdquill that knows plan (on or off) and not issue, and a desk with a kinds folder."""
    config = instance.ws / '.ws' / 'config'
    config.write_text(config.read_text() + '[role "plan"]\n\tpath = plans/<package>/<name>/\n\tkind = plan\n'
                      '\tshape = folder\n[role "issue"]\n\tpath = issues/<package>/<number>-<name>.md\n'
                      '\tkind = issue\n')
    (instance.ws / 'templates' / 'plan').mkdir(parents=True)
    tools = instance.home / 'tools'
    tools.mkdir()
    fake = tools / 'mdquill'
    fake.write_text('#!/bin/sh\n[ "$2" = plan ] || exit 2\n'
                    f'echo \'{{"kind": "plan", "enabled": {"true" if enabled else "false"}, "extends": []}}\'\n')
    fake.chmod(0o755)
    mdquill_config = instance.home / '.config' / 'mdquill' / 'config'
    mdquill_config.parent.mkdir(parents=True)
    mdquill_config.write_text('[lookup]\n\tdirs = .mdquill .ws/mdquill\n')
    return f'{tools}:/usr/bin:/bin'


def describe_roles():
    def it_lists_each_role_with_its_kind_and_state(instance, monkeypatch, capsys):
        path = roles_setup(instance)
        code, out, _ = run(instance, monkeypatch, capsys, '-C', 'renderer', 'document', 'roles', PATH=path)
        assert code == 0 and out == ('role   kind   state    path\n'
                                     'plan   plan   on       plans/<package>/<name>/\n'
                                     'issue  issue  missing  issues/<package>/<number>-<name>.md\n')

    def it_prints_a_roles_fields(instance, monkeypatch, capsys):
        path = roles_setup(instance)
        assert run(instance, monkeypatch, capsys, '-C', 'renderer', 'document', 'roles', 'plan', PATH=path) == (
            0, 'role: plan\nkind: plan (on)\npath: plans/<package>/<name>/\nshape: folder\ntrackable: no\n'
               'template: ~/ws/templates/plan\n', '')

    def it_exits_1_with_the_reason_when_the_kind_is_off(instance, monkeypatch, capsys):
        path = roles_setup(instance, enabled=False)
        code, out, err = run(instance, monkeypatch, capsys, '-C', 'renderer', 'document', 'roles', 'plan', PATH=path)
        assert code == 1 and 'kind: plan (off)\n' in out
        assert err.startswith("ws document: the kind 'plan' is turned off here")

    def it_exits_1_when_no_scope_defines_the_kind(instance, monkeypatch, capsys):
        path = roles_setup(instance)
        code, _, err = run(instance, monkeypatch, capsys, '-C', 'renderer', 'document', 'roles', 'issue', PATH=path)
        assert code == 1 and "no scope defines the kind 'issue'" in err


    def it_says_in_one_line_that_mdquill_is_missing(instance, monkeypatch, capsys):
        roles_setup(instance)
        code, out, err = run(instance, monkeypatch, capsys, '-C', 'renderer', 'document', 'roles', 'plan')
        assert (code, out) == (1, '') and err.startswith('ws document: mdquill is not installed: ')
        assert len(err.splitlines()) == 1


def describe_session_hook():
    def it_warns_the_session_and_the_user_when_no_kinds_are_around(instance, monkeypatch, capsys):
        import json
        code, out, _ = run(instance, monkeypatch, capsys, 'document', '--session-hook',
                           CLAUDE_PROJECT_DIR=str(instance.renderer))
        said = json.loads(out)
        assert code == 0 and said['systemMessage'].startswith('ws: no document kinds around the workspace renderer')
        assert said['hookSpecificOutput'] == {'hookEventName': 'SessionStart',
                                              'additionalContext': said['systemMessage']}

    def it_says_nothing_when_the_desk_has_kinds(instance, monkeypatch, capsys):
        (instance.ws / '.ws' / 'mdquill' / 'kinds').mkdir(parents=True)
        config = instance.home / '.config' / 'mdquill' / 'config'
        config.parent.mkdir(parents=True)
        config.write_text('[lookup]\n\tdirs = .mdquill .ws/mdquill\n')
        assert run(instance, monkeypatch, capsys, 'document', '--session-hook',
                   CLAUDE_PROJECT_DIR=str(instance.renderer)) == (0, '', '')

    def it_says_nothing_outside_a_workspace(instance, monkeypatch, capsys, tmp_path):
        assert run(instance, monkeypatch, capsys, 'document', '--session-hook',
                   CLAUDE_PROJECT_DIR=str(tmp_path)) == (0, '', '')
