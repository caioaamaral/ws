"""ws.documents.kinds: an instance's kinds copied, the warning for a workspace with no kinds around it, a role's
state."""
import pytest

from ws.documents import DocumentError
from ws.documents.kinds import copy, missing, role_state, scopes_around
from ws.workspace import Workspace

ROLES = ('[role "plan"]\n\tpath = plans/<package>/<name>/\n\tkind = plan\n\tshape = folder\n'
         '[role "issue"]\n\tpath = issues/<package>/<number>-<name>.md\n\tkind = issue\n'
         '[role "brief"]\n\tpath = .ws/agents/briefs/<name>.md\n')


def kinds_folder(root, *names):
    for name in names:
        folder = root / '.ws' / 'mdquill' / 'kinds' / name
        folder.mkdir(parents=True)
        (folder / 'kind.yaml').write_text(f'kind: {name}\n')
        (folder / 'template.md').write_text(f'# {name}\n')


def root_scope(root):
    """The lookup line ws housekeeping writes in an isolated workspace's or the instance's scope."""
    (root / '.ws' / 'mdquill').mkdir(parents=True, exist_ok=True)
    (root / '.ws' / 'mdquill' / 'config').write_text('[lookup]\n\troot = true\n')


def looked_for(instance, dirs='.mdquill .ws/mdquill'):
    config = instance.home / '.config' / 'mdquill' / 'config'
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(f'[lookup]\n\tdirs = {dirs}\n')


def describe_copy():
    def it_copies_the_kinds_and_guidelines_into_a_folder_that_may_not_exist(tmp_path):
        source, dest = tmp_path / 'desk', tmp_path / 'new' / 'desk'
        kinds_folder(source, 'plan', 'report')
        (source / '.ws' / 'mdquill' / 'guidelines').mkdir()
        (source / '.ws' / 'mdquill' / 'guidelines' / 'clean-run.md').write_text('---\nkinds: [report]\n---\n')
        (source / '.ws' / 'mdquill' / 'documents.tsv').write_text('row\n')
        (source / '.ws' / 'mdquill' / 'config').write_text('[kind "plan"]\n\tvia = ws document write\n')
        assert copy(source, dest) == ['kinds/plan', 'kinds/report', 'guidelines/clean-run.md']
        scope = dest / '.ws' / 'mdquill'
        assert (scope / 'kinds' / 'plan' / 'template.md').read_text() == '# plan\n'
        assert (scope / 'guidelines' / 'clean-run.md').is_file()
        assert not (scope / 'documents.tsv').exists() and not (scope / 'config').exists()

    def it_refuses_a_source_with_no_kinds(tmp_path):
        with pytest.raises(DocumentError, match='no kinds to copy'):
            copy(tmp_path / 'empty', tmp_path / 'new')
        assert not (tmp_path / 'new').exists()

    def it_refuses_a_kind_the_destination_has_and_copies_nothing(tmp_path):
        kinds_folder(tmp_path / 'desk', 'plan', 'report')
        kinds_folder(tmp_path / 'new', 'report')
        with pytest.raises(DocumentError, match='already has kinds/report'):
            copy(tmp_path / 'desk', tmp_path / 'new')
        assert not (tmp_path / 'new' / '.ws' / 'mdquill' / 'kinds' / 'plan').exists()


def describe_missing():
    def it_says_nothing_when_the_instance_around_has_kinds(instance):
        kinds_folder(instance.ws, 'plan')
        looked_for(instance)
        workspace = Workspace(instance.robots_sim)
        assert scopes_around(instance.context(), workspace) == [instance.ws / '.ws' / 'mdquill' / 'kinds']
        assert missing(instance.context(), workspace) is None

    def it_warns_a_workspace_with_no_kinds_around_it(instance):
        looked_for(instance)
        text = missing(instance.context(), Workspace(instance.renderer))
        assert text.startswith('ws: no document kinds around the workspace renderer (no .ws/mdquill/kinds/ in it '
                               'or in a folder above it), so the role skills')

    def it_counts_the_workspaces_own_kinds(instance):
        kinds_folder(instance.renderer, 'plan')
        looked_for(instance)
        assert missing(instance.context(), Workspace(instance.renderer)) is None

    def it_looks_only_inside_an_isolated_workspace_whose_scope_ends_the_walk(instance):
        kinds_folder(instance.ws, 'plan')
        looked_for(instance)
        config = instance.renderer / '.ws' / 'config'
        config.write_text(config.read_text() + '\tisolated = true\n')
        root_scope(instance.renderer)
        text = missing(instance.context(), Workspace(instance.renderer))
        assert text.startswith('ws: no document kinds in the isolated workspace renderer (no .ws/mdquill/kinds/ in '
                               'it), so the role skills')
        assert text.endswith('An isolated workspace reads nothing of its instance: it needs kinds of its own in its '
                             '.ws/mdquill/kinds/.')

    def it_stops_at_the_scope_whose_config_says_root(instance):
        kinds_folder(instance.home, 'plan')
        kinds_folder(instance.ws, 'report')
        looked_for(instance)
        workspace = Workspace(instance.renderer)
        assert scopes_around(instance.context(), workspace) == [instance.ws / '.ws' / 'mdquill' / 'kinds',
                                                                instance.home / '.ws' / 'mdquill' / 'kinds']
        root_scope(instance.ws)
        assert scopes_around(instance.context(), workspace) == [instance.ws / '.ws' / 'mdquill' / 'kinds']

    def it_needs_the_lookup_dirs_for_an_isolated_workspace_too(instance):
        kinds_folder(instance.renderer, 'plan')
        looked_for(instance, dirs='.mdquill')
        config = instance.renderer / '.ws' / 'config'
        config.write_text(config.read_text() + '\tisolated = true\n')
        assert 'run ws bootstrap' in missing(instance.context(), Workspace(instance.renderer))

    def it_warns_a_workspace_outside_its_instance_whatever_the_order(instance, tmp_path):
        kinds_folder(instance.ws, 'plan')
        looked_for(instance)
        config = instance.ws / '.ws' / 'config'
        config.write_text(config.read_text() + '[lookup]\n\torder = instance-first\n')
        outside = tmp_path / 'elsewhere' / 'renderer'
        outside.parent.mkdir()
        instance.renderer.rename(outside)
        assert 'no document kinds around the workspace renderer' in missing(instance.context(), Workspace(outside))

    def it_warns_when_mdquill_does_not_look_for_the_kinds(instance):
        kinds_folder(instance.ws, 'plan')
        looked_for(instance, dirs='.mdquill')
        assert 'run ws bootstrap' in missing(instance.context(), Workspace(instance.renderer))


class FakeMdquill:
    """mdquill's answers for each kind (`kinds <kind> --json`, None for one no scope defines)."""

    def __init__(self, answers):
        self.answers = answers

    def known(self, kind, cwd):
        return self.answers.get(kind)


def describe_role_state():
    def _state(instance, role, answers, template=True, dirs='.mdquill .ws/mdquill', template_kind=None):
        config = instance.ws / '.ws' / 'config'
        config.write_text(config.read_text() + ROLES)
        if template:
            (instance.ws / 'templates' / 'plan').mkdir(parents=True)
            (instance.ws / 'templates' / 'plan' / '{{name}}.md').write_text('---\nkind: plan\n---\n# {{name}}\n')
        if template_kind:
            (instance.ws / 'templates' / 'plan' / 'todo.md').write_text(f'---\nkind: {template_kind}\n---\n# todo\n')
        (instance.renderer / 'plans').mkdir()
        (instance.renderer / 'plans' / 'README.md').write_text('# Plans\n')
        looked_for(instance, dirs)
        return role_state(instance.context(), Workspace(instance.renderer), role, FakeMdquill(answers))

    def it_is_on_with_its_fields_and_index(instance):
        found = _state(instance, 'plan', {'plan': {'enabled': True}})
        assert (found.usable, found.kind, found.shape, found.track) == (True, 'plan', 'folder', False)
        assert found.template == instance.ws / 'templates' / 'plan'
        assert found.index == instance.renderer / 'plans' / 'README.md'

    def it_has_no_index_when_the_top_folder_has_no_readme(instance):
        assert _state(instance, 'issue', {'issue': {}}).index is None

    def it_is_off_when_a_scope_turns_the_kind_off(instance):
        found = _state(instance, 'plan', {'plan': {'enabled': False}})
        assert found.state == 'off' and found.reason.startswith("the kind 'plan' is turned off here")

    def it_is_missing_when_no_scope_defines_the_kind(instance):
        found = _state(instance, 'plan', {})
        assert found.state == 'missing' and "no scope defines the kind 'plan'" in found.reason

    def it_is_missing_when_the_role_names_no_kind(instance):
        assert 'names no kind' in _state(instance, 'brief', {}).reason

    def it_is_missing_when_a_folder_roles_template_is_gone(instance):
        assert 'no template plan/' in _state(instance, 'plan', {'plan': {}}, template=False).reason

    def it_is_missing_when_a_kind_its_template_names_is(instance):
        found = _state(instance, 'plan', {'plan': {}}, template_kind='worklist')
        assert found.state == 'missing'
        assert "no scope defines the kind 'worklist' (named in its template plan/)" in found.reason

    def it_is_off_when_a_kind_its_template_names_is(instance):
        found = _state(instance, 'plan', {'plan': {}, 'worklist': {'enabled': False}}, template_kind='worklist')
        assert found.state == 'off' and found.reason.startswith("the kind 'worklist' (named in its template plan/) is")

    def it_says_to_run_bootstrap_when_mdquill_does_not_look_for_the_kinds(instance):
        found = _state(instance, 'plan', {'plan': {}}, dirs='.mdquill')
        assert found.state == 'missing' and 'run ws bootstrap' in found.reason

    def it_refuses_an_unknown_role(instance):
        with pytest.raises(DocumentError, match="no role 'memo'"):
            _state(instance, 'memo', {})
