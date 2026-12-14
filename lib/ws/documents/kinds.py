"""The document kinds around a workspace, as ws sees them: whether a role has a kind to write from, whether a
workspace has any kinds of an instance around it, and an instance's kinds copied into a new one.

`ws` holds no kind: the instance or a workspace defines its kinds in its `.ws/mdquill/kinds/`, and mdquill
finds them by walking up from the document. A role whose kind no scope defines, or one turned off
(`mdquill kinds <kind> off`), has no skill: `ws document roles <role>` says so in one line, and the role's skill
stops there. A workspace cloned alone, with no such folder in it or above it, has the user's primitives only (a
README, an ADR, a PR, an issue); `missing` says so when a session starts there.
"""
from __future__ import annotations

import shutil
from pathlib import Path

from . import DocumentError
from .table import MDQUILL_DIR, looked_for
from .write import FRONT_KIND, Mdquill
from ..config import ConfigFile
from ..context import Context
from ..roles import Roles
from ..workspace import Workspace

KINDS = 'kinds'
COPIED = (KINDS, 'guidelines')  # a kind's guidelines (`kinds: [report]`) belong with it; the table and config do not


def copy(source: Path, dest: Path) -> list[str]:
    """Copy the kinds of the instance or repository at source (its `.ws/mdquill/kinds/` and `guidelines/`) into dest's
    `.ws/mdquill/`, made when missing; the new folder then owns them. Refuses a source with no kinds, and a kind or
    guideline dest already has. Returns the folders and files copied, relative to dest's `.ws/mdquill/`."""
    origin, target = source / MDQUILL_DIR, dest / MDQUILL_DIR
    if not (origin / KINDS).is_dir():
        raise DocumentError(f'{source}: no kinds to copy (no {MDQUILL_DIR}/{KINDS}/)')
    entries = [(part, entry) for part in COPIED if (origin / part).is_dir()
               for entry in sorted((origin / part).iterdir())]
    clashes = [f'{part}/{entry.name}' for part, entry in entries if (target / part / entry.name).exists()]
    if clashes:
        raise DocumentError(f'{target}: already has {", ".join(clashes)}')
    for part, entry in entries:
        (target / part).mkdir(parents=True, exist_ok=True)
        if entry.is_dir():
            shutil.copytree(entry, target / part / entry.name, symlinks=True)
        else:
            shutil.copy2(entry, target / part / entry.name, follow_symlinks=False)
    return [f'{part}/{entry.name}' for part, entry in entries]


def is_root(scope: Path) -> bool:
    """Whether the scope's config ends mdquill's walk (`[lookup] root`, read as git reads a boolean)."""
    return (scope / 'config').is_file() and ConfigFile(scope / 'config', strict=False).get_bool('lookup.root')


def scopes_around(context: Context, workspace: Workspace) -> list[Path]:
    """The kinds folders `ws document write` would find for the workspace, as mdquill's walk up finds them: the
    workspace's scope and each folder's above it, up to the one whose config says `[lookup] root = true` (an
    isolated workspace's own, else the instance's). One stat per folder, no mdquill run: this runs at every session
    start."""
    root, scopes = workspace.root.resolve(), []
    for folder in (root, *root.parents):
        scopes.append(folder / MDQUILL_DIR)
        if is_root(scopes[-1]):
            break
    return [scope / KINDS for scope in scopes if (scope / KINDS).is_dir()]


def missing(context: Context, workspace: Workspace) -> str | None:
    """The warning for a session starting in this workspace when the role skills cannot find an instance's kinds,
    or None. Two cases: no kinds folder where `ws document write` looks (a workspace cloned alone, or isolated
    without kinds of its own), and kinds that mdquill does not look for (`.ws/mdquill` missing from its
    `[lookup] dirs`)."""
    skills = 'so the role skills whose kind the instance defines (ws:plan, ws:report, ws:handoff...) are off here'
    if not scopes_around(context, workspace):
        if workspace.isolated:
            return (f'ws: no document kinds in the isolated workspace {workspace.name} (no {MDQUILL_DIR}/{KINDS}/ in '
                    f'it), {skills}; the primitives (README, ADR, PR, issue) still work. An isolated workspace reads '
                    f'nothing of its instance: it needs kinds of its own in its {MDQUILL_DIR}/{KINDS}/.')
        return (f'ws: no document kinds around the workspace {workspace.name} (no {MDQUILL_DIR}/{KINDS}/ in it or '
                f'in a folder above it), {skills}; the primitives (README, ADR, PR, issue) still work. A workspace '
                f'finds the instance\'s kinds when it sits inside its instance, or carries its own in its '
                f'{MDQUILL_DIR}/{KINDS}/.')
    if not looked_for(context):
        return (f'ws: mdquill does not look for {MDQUILL_DIR} folders, so it finds none of the kinds around the '
                f'workspace {workspace.name}, and the role skills are off: run ws bootstrap, which adds it to '
                'mdquill\'s [lookup] dirs.')
    return None


class RoleState:
    """A role as its skill needs it: its fields, the kind it writes from and whether a document can be written from
    it, and the index a document of the role is listed in (the README of the role's top folder, when there is one)."""

    __slots__ = ('role', 'kind', 'path', 'shape', 'track', 'made_by', 'template', 'index', 'state', 'reason')

    def __init__(self, role, kind, path, shape, track, made_by, template, index, state, reason):
        self.role, self.kind, self.path, self.shape, self.track = role, kind, path, shape, track
        self.made_by, self.template, self.index, self.state, self.reason = made_by, template, index, state, reason

    @property
    def usable(self) -> bool:
        return self.state == 'on'


def template_kinds(template: Path) -> list[str]:
    """The kinds the files of a folder role's template name in their frontmatter, each once."""
    found = (FRONT_KIND.match(source.read_text(errors='ignore'))
             for source in sorted(template.rglob('*.md')) if source.is_file())
    return list(dict.fromkeys(match.group(1) for match in found if match))


def role_state(context: Context, workspace: Workspace, role: str, mdquill: Mdquill) -> RoleState:
    """The role's state in the workspace, as `ws document write` would find it: the role's kind and every kind its
    template's files name, each known to mdquill and on, in the scopes `mdquill` is given."""
    roles = Roles(context, workspace)
    names = roles.names()
    if role not in names:
        raise DocumentError(f'no role {role!r} (the roles here: {", ".join(names) or "none"}; they are set in '
                            '.ws/config)')
    kind, path = roles.get(role, 'kind'), roles.get(role, 'path')
    shape, track = roles.get(role, 'shape') or 'file', roles.get(role, 'track') == 'true'
    made_by = roles.made_by(role)
    template = roles.template(role) if shape == 'folder' and not made_by else None
    top = path.split('/', 1)[0]
    index = workspace.root / top / 'README.md' if '/' in path and '<' not in top else None
    index = index if index is not None and index.is_file() else None

    def result(state: str, reason: str = '') -> RoleState:
        return RoleState(role, kind, path, shape, track, made_by, template, index, state, reason)

    if not kind:
        return result('missing', f'the role {role!r} names no kind (role.{role}.kind in .ws/config)')
    if made_by:
        return result('made-by', f'the documents of the role {role!r} are made by `{made_by}`, not by ws document '
                                 'write')
    if shape == 'folder' and template is None:
        return result('missing', f'the role {role!r} is a folder, and no template {role}/ is found')
    if not looked_for(context):
        return result('missing', f'mdquill does not look for {MDQUILL_DIR} folders, where the kinds of the '
                                 'workspaces are: run ws bootstrap, which adds it to its [lookup] dirs')
    for needed in [kind] + [other for other in (template_kinds(template) if template else []) if other != kind]:
        found = mdquill.known(needed, workspace.root)
        what = f'the kind {needed!r}' + ('' if needed == kind else f' (named in its template {role}/)')
        if found is None:
            return result('missing', f'no scope defines {what} here (mdquill kinds lists those it has), so the role '
                                     f'{role!r} has no skill in {workspace.name}')
        if found.get('enabled') is False:
            return result('off', f'{what} is turned off here (mdquill kinds {needed} shows where; mdquill kinds '
                                 f'{needed} on turns it back on), so the role {role!r} has no skill')
    return result('on')
