"""ws.lib.links: the instance's links, as findings the commands print (the ci job links runs it end to end)."""
import importlib
import os

from conftest import write_config
from ws.lib import links

SECTIONS = ('[link "plans"]\n\tat = plans/<ws path>\n\tto = <ws path>/plans\n\teach = workspace\n'
            '[link "experiments"]\n\tat = experiments/<ws>.<report>\n\tto = <ws path>/repports/<report>\n'
            '\teach = report\n')


def with_sections(instance):
    with open(instance.ws / '.ws' / 'config', 'a') as config:
        config.write(SECTIONS)
    (instance.renderer / 'plans').mkdir()
    (instance.robots_sim / 'repports' / 'arm-run').mkdir(parents=True)


def describe_findings():
    def it_is_imported_without_running_anything():
        assert importlib.reload(links).findings is not None
        assert not hasattr(links, 'out_lines')

    def it_says_there_is_no_instance_where_home_is_none(tmp_path):
        assert links.findings(tmp_path, tmp_path) == [('ok', f'no instance at {tmp_path}: no links to keep')]

    def it_says_an_instance_without_sections_keeps_no_links(instance):
        found = links.findings(instance.ws, instance.ws)
        assert ('ok', 'no [link "<name>"] section in .ws/config: no links to keep') in found
        assert found[0] == ('section', "the instance's links (none declared)")

    def it_reports_the_missing_links_on_check_and_makes_them_otherwise(instance):
        with_sections(instance)
        found = links.findings(instance.ws, instance.ws, check=True)
        assert ('problem', 'plans/renderer: missing (-> ../renderer/plans, renderer\'s plans)') in found
        assert not os.path.lexists(instance.ws / 'plans' / 'renderer')
        found = links.findings(instance.ws, instance.ws)
        assert ('made', 'plans/renderer -> ../renderer/plans') in found
        assert ('made', 'experiments/robots-sim.arm-run -> ../robots/robots-sim/repports/arm-run') in found
        assert os.readlink(instance.ws / 'plans' / 'renderer') == '../renderer/plans'
        assert ('ok', '2 link(s) for 2 workspace(s)') in links.findings(instance.ws, instance.ws, check=True)

    def it_tells_a_workspace_whether_the_root_is_behind(instance):
        with_sections(instance)
        assert links.findings(instance.renderer, instance.ws, check=True) == [
            ('note', "the root's links are out of date for this workspace (1): ws -C hub-1 housekeeping")]
        links.findings(instance.ws, instance.ws)
        assert links.findings(instance.renderer, instance.ws) == [
            ('ok', "the root's links to this workspace are up to date")]

    def it_reads_a_workspace_name_with_a_space(instance):
        with_sections(instance)
        write_config(instance.ws / 'my tools' / '.ws' / 'config', '[workspace]\n\tname = my tools\n\tkind = packages\n')
        (instance.ws / 'my tools' / 'plans').mkdir()
        with open(instance.ws / '.ws' / 'config', 'a') as config:
            config.write('[workspace "my tools"]\n\tpath = my tools\n')
        assert ('made', 'plans/my tools -> ../my tools/plans') in links.findings(instance.ws, instance.ws)

    def it_reports_a_crash_last_after_what_it_found(instance, monkeypatch):
        with_sections(instance)

        def broken(*args):
            raise RuntimeError('boom')
        monkeypatch.setattr(links, 'topics', broken)
        found = links.findings(instance.ws, instance.ws)
        assert ('made', 'plans/renderer -> ../renderer/plans') in found
        assert found[-1] == ('problem', 'lib/ws/lib/links.py stopped: RuntimeError: boom')
