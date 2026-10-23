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
            1, '', "ws document: unknown command 'frob' (write, mv)\n")


def describe_write():
    def it_needs_a_workspace(instance, monkeypatch, capsys):
        assert run(instance, monkeypatch, capsys, 'document', 'write', 'plan', 'x') == (
            1, '', 'ws document: no active workspace (ws activate <name>, or ws -C <name> document write ...)\n')
