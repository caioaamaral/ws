"""ws.commands.ci: the layers of jobs `ws ci` hands to the runner."""
import os

from conftest import make_workspace
from ws.commands.ci import layers, target
from ws.workspace import Workspace


def shown(found, instance, tool):
    return ['tool' if layer == tool / 'ci' else str(layer.relative_to(instance.ws)) for layer in found]


def with_ci(*folders):
    for folder in folders:
        (folder / 'ci' / 'jobs').mkdir(parents=True)


def describe_layers():
    def it_reads_the_tool_then_the_listing_instance_then_the_workspace(instance, tmp_path):
        with_ci(instance.ws, instance.robots_sim)
        context = instance.context(tool=tmp_path / 'tool')
        found = layers(context, Workspace(instance.robots_sim.resolve()))
        assert shown(found, instance, context.tool) == ['tool', 'ci', 'robots/robots-sim/ci']

    def it_skips_a_layer_without_a_ci_folder(instance, tmp_path):
        with_ci(instance.robots_sim)
        context = instance.context(tool=tmp_path / 'tool')
        assert shown(layers(context, Workspace(instance.robots_sim.resolve())), instance, context.tool) == \
            ['tool', 'robots/robots-sim/ci']

    def it_gives_the_instance_its_own_layer_once(instance, tmp_path):
        with_ci(instance.ws)
        context = instance.context(tool=tmp_path / 'tool')
        assert shown(layers(context, Workspace(instance.ws.resolve())), instance, context.tool) == ['tool', 'ci']

    def it_leaves_the_instance_out_for_an_isolated_or_unlisted_workspace(instance, tmp_path):
        alone = make_workspace(instance.ws / 'alone', 'alone', extra='\tisolated = true\n')
        stray = make_workspace(instance.ws / 'stray', 'stray')
        with open(instance.ws / '.ws' / 'config', 'a', encoding='utf-8') as config:
            config.write('[workspace "alone"]\n\tpath = alone\n')
        with_ci(instance.ws, alone, stray)
        context = instance.context(tool=tmp_path / 'tool')
        assert shown(layers(context, Workspace(alone.resolve())), instance, context.tool) == ['tool', 'alone/ci']
        assert shown(layers(context, Workspace(stray.resolve())), instance, context.tool) == ['tool', 'stray/ci']

    def it_never_takes_a_ci_folder_reached_through_a_link(instance, tmp_path):
        tool = tmp_path / 'tool'
        (tool / 'ci' / 'jobs').mkdir(parents=True)
        os.symlink(tool / 'ci', instance.ws / 'ci')   # the instance's old link into the tool
        with_ci(instance.renderer)
        context = instance.context(tool=tool)
        assert shown(layers(context, Workspace(instance.renderer.resolve())), instance, tool) == ['tool', 'renderer/ci']

    def it_reads_the_tool_alone_without_a_workspace(instance, tmp_path):
        context = instance.context(tool=tmp_path / 'tool')
        assert layers(context, None) == [tmp_path / 'tool' / 'ci']


def describe_target():
    def it_takes_the_last_workspace_as_the_runner_does():
        assert target(['-C', 'a', '--ws', 'b', '--list']) == (False, 'b')

    def it_skips_an_options_value():
        assert target(['--since', '-C', 'self']) == (False, None)

    def it_reads_tooling_and_no_workspace():
        assert target(['--tooling', '--all']) == (True, None)
