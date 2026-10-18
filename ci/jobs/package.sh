#!/usr/bin/env bash
# `ws package new`: in a workspace of kind packages, makes src/<name> from the built-in template package/ (README,
# CHANGELOG, docs/architecture.md, docs/adr/, its .gitignore), placeholders filled, a git repository with nothing
# committed, a link in packages/ and a folder in the VS Code file; the workspace's own templates/package/ wins; refused
# in an autoproj workspace without --kind, for a name that exists, and outside a workspace; --dry-run writes nothing.
set -uo pipefail
ws=$WS_TOOL/bin/ws
status=0
fail() { echo "   FAIL: $*"; status=1; }
sandbox=$(mktemp -d)
unset WS_TARGET WS_ACTIVE CLAUDE_PROJECT_DIR
trap 'rm -rf "$sandbox"' EXIT
export WS_HOME=$sandbox/home WS_DATA=$sandbox/data GIT_CONFIG_GLOBAL=$sandbox/gitconfig
mkdir -p "$WS_HOME" "$WS_DATA"
cp -a "$WS_TOOL/templates" "$WS_DATA/templates"
"$ws" workspace new pk --kind packages --no-plugins >/dev/null 2>&1 || fail 'ws workspace new pk'
"$ws" workspace new ap --kind autoproj --no-plugins >/dev/null 2>&1 || fail 'ws workspace new ap'
root=$WS_HOME/pk

out=$("$ws" -C pk package new tool-a --description 'Does a thing.' 2>&1) || fail "ws package new: $out"
dir=$root/src/tool-a
for file in README.md CHANGELOG.rst docs/architecture.md docs/adr/README.md .gitignore; do
  [[ -f $dir/$file ]] || fail "no $file"
done
[[ -e $dir/.gitignore.template ]] && fail '.gitignore.template copied as is'
grep -rln '{{' "$dir" --exclude-dir=.git | sed 's/^/   FAIL: placeholder left in /' | grep . && status=1
grep -q '^# tool-a' "$dir/README.md" && grep -q 'Does a thing.' "$dir/README.md" || fail 'README: name and description'
[[ -d $dir/.git && -z $(git -C "$dir" log --oneline 2>/dev/null) ]] || fail 'a git repository, nothing committed'
[[ -L $root/packages/tool-a && $(git config -f "$root/.ws/manifest" package.tool-a.path) == src/tool-a ]] ||
  fail 'shown in packages/ and the manifest'
grep -q '"path": "src/tool-a"' "$root/pk.code-workspace" || fail 'a folder in pk.code-workspace'

mkdir -p "$root/templates/package"
echo '# {{name}} (mine)' >"$root/templates/package/README.md"
"$ws" -C pk package new tool-b >/dev/null 2>&1 || fail 'ws package new with the workspace template'
[[ $(cat "$root/src/tool-b/README.md" 2>/dev/null) == '# tool-b (mine)' ]] || fail "the workspace's templates/package/ does not win"

"$ws" -C pk package new tool-a >/dev/null 2>&1 && fail 'a package that exists accepted'
"$ws" -C pk package new Tool_C >/dev/null 2>&1 && fail 'a name with capitals or _ accepted'
out=$("$ws" -C ap package new x 2>&1) && fail 'autoproj without --kind accepted'
grep -q 'buildconf lists the packages' <<<"$out" || fail "autoproj: the message says why ($out)"
(cd / && "$ws" package new x >/dev/null 2>&1) && fail 'outside a workspace accepted'
"$ws" -C pk package new tool-d --dry-run >/dev/null 2>&1
[[ -e $root/src/tool-d ]] && fail '--dry-run wrote files'
((status)) || echo '   ws package new: the template, the repository, packages/, the VS Code file, the overrides and refusals checked'
exit $status
