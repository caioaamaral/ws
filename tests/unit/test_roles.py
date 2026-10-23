"""ws.roles: roles, the lookup policy and templates."""
from conftest import make_workspace, write_config
from ws.roles import Roles, copy_template, scope_root, valid_name
from ws.workspace import Workspace

ROLES = '[role "plan"]\n\tpath = plans/<package>/<name>/\n\tshape = folder\n[role "issue"]\n\tpath = issues/\n'


def with_roles(instance, extra=''):
    path = instance.ws / '.ws' / 'config'
    path.write_text(path.read_text() + ROLES + extra)


def describe_names_of_roles():
    def it_lists_the_instances_roles_then_the_workspaces_own(instance):
        with_roles(instance)
        make_workspace(instance.renderer, 'renderer', extra='[role "report"]\n\tpath = experiments/\n')
        assert Roles(instance.context(), Workspace(instance.renderer)).names() == ['plan', 'issue', 'report']

    def it_reads_none_of_the_instance_for_an_isolated_workspace(instance):
        with_roles(instance)
        make_workspace(instance.renderer, 'renderer', extra='\tisolated = true\n')
        assert Roles(instance.context(), Workspace(instance.renderer)).names() == []


def describe_a_roles_key():
    def it_takes_the_workspaces_value_over_the_instances(instance):
        with_roles(instance)
        make_workspace(instance.renderer, 'renderer', extra='[role "issue"]\n\tpath = tickets/\n')
        assert Roles(instance.context(), Workspace(instance.renderer)).get('issue', 'path') == 'tickets/'

    def it_falls_back_to_the_instance(instance):
        with_roles(instance)
        assert Roles(instance.context(), Workspace(instance.renderer)).get('plan', 'shape') == 'folder'

    def it_keeps_the_instances_value_for_a_final_role(instance):
        with_roles(instance, '[role "issue"]\n\tfinal = true\n')
        make_workspace(instance.renderer, 'renderer', extra='[role "issue"]\n\tpath = tickets/\n')
        assert Roles(instance.context(), Workspace(instance.renderer)).get('issue', 'path') == 'issues/'

    def it_keeps_the_instances_value_when_the_order_is_instance_first(instance):
        with_roles(instance, '[lookup]\n\torder = instance-first\n')
        make_workspace(instance.renderer, 'renderer', extra='[role "issue"]\n\tpath = tickets/\n')
        assert Roles(instance.context(), Workspace(instance.renderer)).get('issue', 'path') == 'issues/'

    def it_reads_the_instances_roles_alone_from_the_instance(instance):
        with_roles(instance)
        assert Roles(instance.context(), Workspace(instance.ws)).get('issue', 'path') == 'issues/'


def describe_the_lookup_policy():
    def it_defaults_to_the_document_and_inner_first(instance):
        roles = Roles(instance.context())
        assert (roles.lookup('scope'), roles.lookup('order')) == ('document', 'inner-first')

    def it_picks_where_the_session_started_with_scope_session(instance):
        with_roles(instance, '[lookup]\n\tscope = session\n')
        context = instance.context(WS_ACTIVE=str(instance.renderer))
        assert scope_root(context, str(instance.robots_sim / 'plans' / 'x.md')).name == 'renderer'

    def it_picks_where_the_document_goes_by_default(instance):
        context = instance.context(WS_ACTIVE=str(instance.renderer))
        assert scope_root(context, str(instance.robots_sim / 'plans' / 'x.md')).name == 'robots-sim'


def describe_templates():
    def it_tries_the_workspace_then_the_instance_then_the_built_ins(instance):
        roles = Roles(instance.context(), Workspace(instance.renderer))
        assert roles.template_dirs('plan') == [instance.renderer / 'templates/plan', instance.ws / 'templates/plan',
                                               instance.home / '.local/share/ws/templates/plan']

    def it_skips_the_workspaces_template_for_a_final_role(instance):
        with_roles(instance, '[role "plan"]\n\tfinal = true\n')
        roles = Roles(instance.context(), Workspace(instance.renderer))
        assert roles.template_dirs('plan')[0] == instance.ws / 'templates/plan'
        assert instance.renderer / 'templates/plan' not in roles.template_dirs('plan')

    def it_returns_the_first_that_exists(instance):
        (instance.ws / 'templates/plan').mkdir(parents=True)
        assert Roles(instance.context(), Workspace(instance.renderer)).template('plan') == instance.ws / 'templates/plan'


def describe_copy_template():
    def it_copies_a_template_for_a_kind(tmp_path):
        template = tmp_path / 'template'
        write_config(template / 'README.md.template', '# {{name}}\n{{#autoproj}}\nautoproj only\n{{/autoproj}}\nall\n')
        write_config(template / 'env.sh@autoproj', 'export X=1\n')
        write_config(template / '{{name}}.code-workspace', '{}\n')
        (template / 'repports').mkdir()
        dest = tmp_path / 'dest'
        copied = copy_template(template, dest, 'packages', 'renderer', fill=lambda text: text.replace('{{name}}', 'R'))
        assert sorted(copied.created) == ['README.md', 'renderer.code-workspace', 'repports/']
        assert (dest / 'README.md').read_text() == '# R\nall\n'
        assert not (dest / 'env.sh').exists()

    def it_leaves_a_file_that_exists(tmp_path):
        template = tmp_path / 'template'
        write_config(template / 'a.md', 'new\n')
        write_config(tmp_path / 'dest' / 'a.md', 'mine\n')
        copied = copy_template(template, tmp_path / 'dest', 'packages', 'x')
        assert copied.skipped == ['a.md'] and (tmp_path / 'dest' / 'a.md').read_text() == 'mine\n'

    def it_writes_nothing_on_a_dry_run(tmp_path):
        write_config(tmp_path / 'template' / 'a.md', 'x\n')
        copied = copy_template(tmp_path / 'template', tmp_path / 'dest', 'packages', 'x', dry=True)
        assert copied.created == ['a.md'] and not (tmp_path / 'dest').exists()


def describe_names():
    def it_takes_lowercase_letters_digits_and_dashes_from_a_letter():
        assert valid_name('robots-sim2')
        assert not valid_name('Robots') and not valid_name('2d') and not valid_name('a_b')
