"""ws.documents.write: a role's document planned and made, with a fake mdquill and mdtrack on PATH."""
import json

import pytest

from ws.documents import DocumentError
from ws.documents.write import Mdquill, apply, fill, next_number, plan
from ws.roles import Roles
from ws.workspace import Workspace

ROLES = ('[role "plan"]\n\tpath = plans/<package>/<name>/\n\tkind = plan\n\tshape = folder\n'
         '[role "issue"]\n\tpath = issues/<package>/<number>-<name>.md\n\tkind = issue\n'
         '[role "note"]\n\tpath = notes/<name>.md\n\tkind = note\n\ttrack = true\n')
KINDS = {'plan': [], 'worklist': [], 'issue': [], 'bug': ['issue'], 'note': [], 'memo': []}
OFF = ['memo']  # kinds turned off in a scope
FAKE_MDQUILL = f'''#!/usr/bin/env python3
import json, os, pathlib, sys
kinds = {json.dumps(KINDS)}
args = [a for a in sys.argv[1:]]
given = None
if '--scopes' in args:
    given = args[args.index('--scopes') + 1]
    del args[args.index('--scopes'):args.index('--scopes') + 2]
scope = None
if '--scope' in args:
    scope = args[args.index('--scope') + 1]
    del args[args.index('--scope'):args.index('--scope') + 2]
    if given and scope not in given.split(':'):
        sys.exit(print(f'mdquill: {{scope}} is not a scope of the document', file=sys.stderr) or 1)
if args[0] == 'kinds' and len(args) > 1:
    if args[1] not in kinds:
        sys.exit(1)
    print(json.dumps({{'name': args[1], 'extends': kinds[args[1]], 'enabled': args[1] not in {json.dumps(OFF)}}}))
elif args[0] == 'kinds':
    print('KIND'); print('\\n'.join(kinds))
elif args[0] == 'write':
    assert os.environ['MDQUILL_VIA'] == 'ws document write'
    open(args[2], 'w').write(f'---\\nkind: {{args[1]}}\\n---\\n\\n# {{args[3]}}\\n')
    assert os.path.isdir(scope), scope
    open(os.path.join(scope, 'documents.tsv'), 'a').write(f'{{args[1]}}\\t{{args[2]}}\\n')
    print(f'wrote {{args[2]}}'); print(f'voice of {{args[1]}}')
elif args[0] == 'retrack':
    old, new = args[1:]
    table = next(folder / '.ws' / 'mdquill' / 'documents.tsv' for folder in pathlib.Path(new).parents
                 if (folder / '.ws' / 'mdquill' / 'documents.tsv').is_file())
    table.write_text(table.read_text().replace(f'\\t{{old}}\\n', f'\\t{{new}}\\n'))
'''
FAKE_MDTRACK = '#!/bin/sh\n[ "$1" = init ] && mv "$2" "${2%.md}.trailer.md"\n'


@pytest.fixture
def tools(tmp_path, monkeypatch):
    folder = tmp_path / 'tools'
    folder.mkdir()
    for name, text in (('mdquill', FAKE_MDQUILL), ('mdtrack', FAKE_MDTRACK)):
        (folder / name).write_text(text)
        (folder / name).chmod(0o755)
    path = f'{folder}:/usr/bin:/bin'
    monkeypatch.setenv('PATH', path)
    return path


def mdquill_dirs(instance, dirs='.mdquill .ws/mdquill'):
    """mdquill's user config, its [lookup] dirs as ws bootstrap sets them."""
    config = instance.home / '.config' / 'mdquill' / 'config'
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(f'[lookup]\n\tdirs = {dirs}\n')


@pytest.fixture
def workspace(instance):
    mdquill_dirs(instance)
    config = instance.ws / '.ws' / 'config'
    config.write_text(config.read_text() + ROLES)
    template = instance.ws / 'templates' / 'plan'
    template.mkdir(parents=True)
    (template / '{{name}}.trailer.md').write_text('---\nkind: plan\n---\n\n# {{name}}: the plan\n')
    (template / 'todo.md').write_text('---\nkind: worklist\n---\n\n# Work list\n')
    (template / 'run.sh').write_text('echo {{name}}\n')
    (template / 'run.sh').chmod(0o755)
    return Workspace(instance.renderer)


def describe_placeholders():
    def it_fills_angle_and_brace_placeholders():
        assert fill('plans/<package>/{{name}}.md', {'package': 'ws', 'name': 'x'}) == 'plans/ws/x.md'

    def it_numbers_after_the_highest_number_in_the_folder(tmp_path):
        assert next_number(tmp_path / 'none') == '0001'
        for name in ('0001-a.md', '0007-b.md', 'README.md'):
            (tmp_path / name).write_text('')
        assert next_number(tmp_path) == '0008'

    def it_counts_the_numbers_archived_from_the_same_folder(tmp_path):
        (tmp_path / 'issues' / 'arm').mkdir(parents=True)
        (tmp_path / 'issues' / 'arm' / '0002-a.md').write_text('')
        (tmp_path / 'archived' / 'issues' / 'arm').mkdir(parents=True)
        (tmp_path / 'archived' / 'issues' / 'arm' / '0005-b.md').write_text('')
        (tmp_path / 'archived' / 'issues' / 'other').mkdir(parents=True)
        (tmp_path / 'archived' / 'issues' / 'other' / '0009-c.md').write_text('')
        assert next_number(tmp_path / 'issues' / 'arm', tmp_path) == '0006'
        assert next_number(tmp_path / 'issues' / 'arm') == '0003'


def describe_mdquill_scopes():
    def scopes(instance, workspace, order=None, isolated=False):
        if order:
            config = instance.ws / '.ws' / 'config'
            config.write_text(config.read_text() + f'[lookup]\n\torder = {order}\n')
        if isolated:
            config = workspace.root / '.ws' / 'config'
            config.write_text(config.read_text() + '\tisolated = true\n')
            workspace = Workspace(workspace.root)
        for root in (instance.ws, workspace.root):
            (root / '.ws' / 'mdquill').mkdir(parents=True, exist_ok=True)
        context = instance.context()
        return Mdquill(context, workspace, Roles(context, workspace)).scopes

    def it_lets_mdquill_walk_up_when_the_workspace_comes_first(instance, workspace):
        assert scopes(instance, workspace) is None

    def it_puts_the_instance_first_when_the_policy_says_so(instance, workspace):
        assert scopes(instance, workspace, 'instance-first') == [instance.ws / '.ws' / 'mdquill',
                                                                 workspace.root / '.ws' / 'mdquill']

    def it_gives_an_isolated_workspace_its_own_scope_only(instance, workspace):
        assert scopes(instance, workspace, isolated=True) == [workspace.root / '.ws' / 'mdquill']


def describe_plan():
    def it_places_a_numbered_file_under_its_package(instance, workspace, tools):
        written = plan(instance.context(PATH=tools), workspace, 'issue', 'slow-start', package='ws')
        assert [str(written.final(item)) for item in written.items] == [
            str(instance.renderer / 'issues' / 'ws' / '0001-slow-start.md')]

    def it_plans_a_folder_from_the_template_and_finds_its_trackable_file(instance, workspace, tools):
        written = plan(instance.context(PATH=tools), workspace, 'plan', 'faster', package='ws')
        made = {item.rel: (item.kind, item.trailer, item.title) for item in written.items}
        assert made == {'faster.md': ('plan', True, 'faster: the plan'), 'run.sh': (None, False, None),
                        'todo.md': ('worklist', False, 'Work list')}

    def it_refuses_an_unknown_role_a_missing_package_and_an_existing_document(instance, workspace, tools):
        context = instance.context(PATH=tools)
        with pytest.raises(DocumentError, match="no role 'nope' \\(the roles here: plan, issue, note"):
            plan(context, workspace, 'nope', 'x')
        with pytest.raises(DocumentError, match='give --package'):
            plan(context, workspace, 'plan', 'x')
        (instance.renderer / 'notes').mkdir()
        (instance.renderer / 'notes' / 'x.trailer.md').write_text('')
        with pytest.raises(DocumentError, match='already exists'):
            plan(context, workspace, 'note', 'x')

    def it_takes_a_kind_that_extends_the_roles_and_refuses_another(instance, workspace, tools):
        context = instance.context(PATH=tools)
        assert plan(context, workspace, 'issue', 'x', kind='bug', package='ws').items[0].kind == 'bug'
        with pytest.raises(DocumentError, match="kind 'note' does not extend 'issue'"):
            plan(context, workspace, 'issue', 'x', kind='note', package='ws')

    def it_refuses_before_making_anything_when_a_kind_is_off_or_missing(instance, workspace, tools):
        config = instance.ws / '.ws' / 'config'
        config.write_text(config.read_text().replace('kind = note', 'kind = memo'))
        with pytest.raises(DocumentError, match="kind 'memo' is turned off here"):
            plan(instance.context(PATH=tools), workspace, 'note', 'x')
        config.write_text(config.read_text().replace('kind = memo', 'kind = memoir'))
        with pytest.raises(DocumentError, match="mdquill has no kind 'memoir' here \\(it has: plan, worklist"):
            plan(instance.context(PATH=tools), workspace, 'note', 'x')
        assert not (instance.renderer / 'notes').exists()

    def it_prints_where_a_trackable_file_role_ends(instance, workspace, tools):
        written = plan(instance.context(PATH=tools), workspace, 'note', 'n1')
        assert written.final(written.items[0]) == instance.renderer / 'notes' / 'n1.trailer.md'

    def it_needs_mdquill(instance, workspace):
        with pytest.raises(DocumentError, match='mdquill is not installed'):
            plan(instance.context(PATH='/nowhere'), workspace, 'issue', 'x', package='ws')


def describe_apply():
    def it_writes_each_kind_through_mdquill_copies_the_rest_and_makes_the_trackable_one(instance, workspace, tools):
        written = plan(instance.context(PATH=tools), workspace, 'plan', 'faster', package='ws')
        voices = apply(written)
        folder = instance.renderer / 'plans' / 'ws' / 'faster'
        assert sorted(path.name for path in folder.iterdir()) == ['faster.trailer.md', 'run.sh', 'todo.md']
        assert (folder / 'run.sh').read_text() == 'echo faster\n' and (folder / 'run.sh').stat().st_mode & 0o100
        assert '# faster: the plan' in (folder / 'faster.trailer.md').read_text()
        assert voices == ['voice of worklist', 'voice of plan']  # the template's files in sorted order


def describe_the_table():
    def it_gives_each_written_file_its_row_in_the_workspaces_own_table(instance, workspace, tools):
        assert not (instance.renderer / '.ws' / 'mdquill').exists()
        apply(plan(instance.context(PATH=tools), workspace, 'plan', 'faster', package='ws'))
        folder = instance.renderer / 'plans' / 'ws' / 'faster'
        assert (instance.renderer / '.ws' / 'mdquill' / 'documents.tsv').read_text().splitlines() == [
            f'worklist\t{folder / "todo.md"}', f'plan\t{folder / "faster.trailer.md"}']  # sorted, as written

    def it_keeps_a_trackable_files_row_under_its_final_name(instance, workspace, tools):
        apply(plan(instance.context(PATH=tools), workspace, 'note', 'idea'))
        assert (instance.renderer / '.ws' / 'mdquill' / 'documents.tsv').read_text() == \
            f'note\t{instance.renderer / "notes" / "idea.trailer.md"}\n'

    def it_names_the_workspaces_own_scope_before_its_folder_exists(instance, workspace, tools):
        config = instance.ws / '.ws' / 'config'
        config.write_text(config.read_text() + '[lookup]\n\torder = instance-first\n')
        (instance.ws / '.ws' / 'mdquill').mkdir(parents=True)
        assert not (workspace.root / '.ws' / 'mdquill').exists()
        apply(plan(instance.context(PATH=tools), workspace, 'issue', 'slow', package='ws'))
        assert (workspace.root / '.ws' / 'mdquill' / 'documents.tsv').read_text() == \
            f'issue\t{workspace.root / "issues" / "ws" / "0001-slow.md"}\n'

    def it_refuses_when_mdquill_does_not_look_for_a_workspaces_scope(instance, workspace, tools):
        mdquill_dirs(instance, '.mdquill')
        with pytest.raises(DocumentError, match=r'mdquill does not look for \.ws/mdquill folders.*run ws bootstrap'):
            plan(instance.context(PATH=tools), workspace, 'issue', 'slow', package='ws')

    def it_says_when_mdquill_is_too_old_for_the_table(instance, workspace, tools, tmp_path):
        written = plan(instance.context(PATH=tools), workspace, 'issue', 'slow', package='ws')
        old = tmp_path / 'tools' / 'mdquill'
        old.write_text("#!/bin/sh\necho \"mdquill: error: unrecognized arguments: --scope\" >&2; exit 2\n")
        with pytest.raises(DocumentError, match='mdquill is older than ws needs'):
            apply(written)
