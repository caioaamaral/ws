#!/usr/bin/env bash
# `ws status`: a workspace's repository, clean or not (changed and not tracked files, no commit, no remote, commits
# not pushed), exit 1 unless clean; on the instance, every workspace it lists, the ones listed but missing, the ones
# found under it and not listed, and a workspace that is no repository.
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
git config --global user.name ci && git config --global user.email ci@example.com
"$ws" workspace new inst --kind instance >/dev/null 2>&1 || fail 'the instance'
"$ws" workspace new a --kind packages --no-plugins >/dev/null 2>&1 || fail 'workspace a'

out=$("$ws" -C a status 2>&1) && fail 'a workspace with nothing committed is clean'
grep -q 'no commit yet' <<<"$out" && grep -q 'not tracked' <<<"$out" || fail "no commit, files not tracked ($out)"
git -C "$WS_HOME/a" add -A && git -C "$WS_HOME/a" commit -qm init
out=$("$ws" -C a status 2>&1) && fail 'no remote counts as clean'
grep -q 'no remote' <<<"$out" || fail "no remote ($out)"
git init -q --bare "$sandbox/a.git" && git -C "$WS_HOME/a" remote add origin "$sandbox/a.git"
git -C "$WS_HOME/a" push -q -u origin main 2>/dev/null
out=$("$ws" -C a status 2>&1) || fail "pushed and committed, not clean ($out)"
grep -q 'main: clean' <<<"$out" || fail "clean ($out)"
git -C "$WS_HOME/a" commit -q --allow-empty -m more
out=$("$ws" -C a status --short 2>&1)
grep -q '1 not pushed to origin/main' <<<"$out" || fail "a commit not pushed ($out)"
git -C "$WS_HOME/a" push -q

git config -f "$WS_HOME/.ws/config" workspace.gone.path gone
mkdir -p "$WS_HOME/b/.ws" && printf '[workspace]\n\tname = b\n\tkind = packages\n' >"$WS_HOME/b/.ws/config"
out=$("$ws" -C inst status 2>&1) && fail 'the instance with nothing committed is clean'
grep -qE '^inst +main: .*no commit yet' <<<"$out" || fail "the instance's own line ($out)"
grep -qE '^a +main: clean' <<<"$out" || fail "a listed workspace ($out)"
grep -qE '^gone +missing at gone' <<<"$out" || fail "a listed workspace missing ($out)"
grep -qE '^b +not a git repository' <<<"$out" && grep -q 'not listed in the instance' <<<"$out" ||
  fail "a workspace not listed, and no repository ($out)"
((status)) || echo '   ws status: committed, pushed, remote, on the instance: listed, missing, not listed checked'
exit $status
