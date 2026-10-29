#!/usr/bin/env bash
# `ws housekeeping` on a sandbox workspace (never a real one): --check finds a packages/ link missing from the
# manifest's view, a missing COLCON_IGNORE, a file no kind index lists and a broken link, changes nothing and exits 1;
# a plain run syncs packages/ and creates the COLCON_IGNORE; then only the judgment problems remain. A workspace of
# kind packages is neither asked for nor given a COLCON_IGNORE. A posted PR draft is found by its file name.
set -uo pipefail
ws=$WS_TOOL/bin/ws
[[ -f $WS_TOOL/lib/ws/commands/housekeeping.py ]] || { echo "   missing $WS_TOOL/lib/ws/commands/housekeeping.py"; exit 1; }
status=0
fail() { echo "   FAIL: $*"; status=1; }
sandbox=$(mktemp -d)
trap 'rm -rf "$sandbox"' EXIT
unset WS_TARGET WS_ACTIVE CLAUDE_PROJECT_DIR
w=$sandbox/w
mkdir -p "$w/.ws" "$w/src/alpha" "$w/issues/pkg" "$w/plans" "$w/packages"
git config -f "$w/.ws/config" workspace.name hk
git config -f "$w/.ws/config" workspace.kind unreal-dev
touch "$w/src/alpha/package.xml" "$w/packages/COLCON_IGNORE"
git config -f "$w/.ws/manifest" package.alpha.path src/alpha
printf '# Issues\n\n| Issue |\n| --- |\n| [one](pkg/0001-one.md) |\n' >"$w/issues/README.md"
printf '# One\n' >"$w/issues/pkg/0001-one.md"
printf '# Two\n\n[gone](nowhere.md)\n' >"$w/issues/pkg/0002-two.md"   # in no index, and a broken link
hk() { env -i HOME="$sandbox" PATH=/usr/bin:/bin "$ws" -C "$w" housekeeping --no-gh "$@" 2>&1; }

snapshot() { (cd "$w" && find . -printf '%p %l\n' | sort); }
before=$(snapshot)
out=$(hk --check); code=$?
[[ $code == 1 ]] || fail "--check exits 1 on problems (got $code)"
grep -q 'alpha: in the manifest, no link' <<<"$out" || fail "--check: the package missing from packages/ ($out)"
grep -q 'issues/ has no COLCON_IGNORE' <<<"$out" || fail '--check: the missing COLCON_IGNORE'
grep -q 'issues/pkg/0002-two.md: in no index' <<<"$out" || fail '--check: the file no index lists'
grep -q 'nowhere.md' <<<"$out" || fail '--check: the broken link'
[[ $(snapshot) == "$before" ]] || fail '--check changed files'

hk >/dev/null
[[ $(readlink "$w/packages/alpha") == ../src/alpha ]] || fail 'housekeeping syncs packages/ with the manifest'
[[ -f $w/issues/COLCON_IGNORE && -f $w/plans/COLCON_IGNORE ]] || fail 'housekeeping creates the COLCON_IGNORE files'
out=$(hk --check)
grep -q 'no link in packages' <<<"$out" && fail 'packages/ still out of sync after a run'
grep -q 'in no index' <<<"$out" || fail 'the judgment problems are left to the user'

printf '| [two](pkg/0002-two.md) |\n' >>"$w/issues/README.md"
printf '# Two\n' >"$w/issues/pkg/0002-two.md"
out=$(hk --check) || fail "--check of a clean workspace exits 0 ($out)"
out=$(env -i HOME="$sandbox" PATH=/usr/bin:/bin "$ws" housekeeping 2>&1) && fail 'housekeeping without a workspace'
grep -q 'no active workspace' <<<"$out" || fail "housekeeping without a workspace says so ($out)"
p=$sandbox/p
mkdir -p "$p/.ws" "$p/src/tool" "$p/plans" "$p/issues"
git config -f "$p/.ws/config" workspace.name kp
git config -f "$p/.ws/config" workspace.kind packages
git config -f "$p/.ws/manifest" package.tool.path src/tool
hkp() { env -i HOME="$sandbox" PATH=/usr/bin:/bin "$ws" -C "$p" housekeeping --no-gh "$@" 2>&1; }
out=$(hkp --check); grep -q COLCON_IGNORE <<<"$out" && fail "kind packages: COLCON_IGNORE checked ($out)"
hkp >/dev/null
[[ -L $p/packages/tool ]] || fail 'kind packages: housekeeping syncs packages/'
[[ -n $(find "$p" -name COLCON_IGNORE) ]] && fail 'kind packages: housekeeping wrote a COLCON_IGNORE'
out=$(hkp --check) || fail "kind packages: --check of a clean workspace exits 0 ($out)"

# isolated: the instance's CLAUDE.md and rules go in claudeMdExcludes, the user's own entries stay; turned off, they go
local_settings=$p/.claude/settings.local.json
git config -f "$p/.ws/config" workspace.isolated true
mkdir -p "$p/.claude" && printf '{"claudeMdExcludes": ["/elsewhere/CLAUDE.md"], "x": 1}\n' >"$local_settings"
out=$(hkp --check); grep -q 'isolated, but the instance still loads' <<<"$out" || fail 'isolated: --check finds the instance loading'
hkp >/dev/null
excludes=$(python3 -c 'import json, sys; print(" ".join(json.load(open(sys.argv[1]))["claudeMdExcludes"]))' "$local_settings")
[[ $excludes == "/elsewhere/CLAUDE.md $sandbox/ws/CLAUDE.md $sandbox/ws/.claude/rules/**" ]] ||
  fail "isolated: claudeMdExcludes written by real path, the user's kept (got $excludes)"
out=$(hkp --check) || fail "isolated: --check after a run exits 0 ($out)"
git config -f "$p/.ws/config" --unset workspace.isolated
hkp >/dev/null
[[ $(python3 -c 'import json, sys; d = json.load(open(sys.argv[1])); print(d["claudeMdExcludes"], d["x"])' "$local_settings") == "['/elsewhere/CLAUDE.md'] 1" ]] ||
  fail 'not isolated: only the instance entries removed'
# isolated, with mdquill: its scope's config ends mdquill's walk ([lookup] root = true); --check finds it missing.
mkdir -p "$sandbox/mdquill-bin" && printf '#!/bin/sh\n' >"$sandbox/mdquill-bin/mdquill" && chmod +x "$sandbox/mdquill-bin/mdquill"
hkm() { env -i HOME="$sandbox" PATH="$sandbox/mdquill-bin:/usr/bin:/bin" "$ws" -C "$p" housekeeping --no-gh "$@" 2>&1; }
git config -f "$p/.ws/config" workspace.isolated true
out=$(hkm --check); grep -q '.ws/mdquill/config should have root = true' <<<"$out" ||
  fail "isolated: --check finds mdquill's root line missing ($out)"
hkm >/dev/null
[[ $(git config -f "$p/.ws/mdquill/config" lookup.root) == true ]] || fail 'isolated: housekeeping writes [lookup] root = true'
out=$(hkm --check) || fail "isolated: --check after the root line exits 0 ($out)"
git config -f "$p/.ws/config" --unset workspace.isolated
hkm >/dev/null
[[ -z $(git config -f "$p/.ws/mdquill/config" lookup.root) ]] || fail 'not isolated: housekeeping takes the root line back'
hkp >/dev/null
# A posted PR draft is found by its file name when its frontmatter has no branch (a fake gh answers for feat-a).
git -C "$p/src/tool" init -q && git -C "$p/src/tool" remote add origin https://github.com/someone/tool.git
mkdir -p "$p/prs/tool" "$sandbox/bin"
printf -- '---\nkind: pr\n---\n\n# Feature A\n' >"$p/prs/tool/feat-a.md"
printf '#!/bin/sh\ncase " $* " in *" --head feat-a "*) echo https://github.com/someone/tool/pull/7 ;; esac\n' >"$sandbox/bin/gh"
chmod +x "$sandbox/bin/gh"
out=$(env -i HOME="$sandbox" PATH="$sandbox/bin:/usr/bin:/bin" "$ws" -C "$p" housekeeping --check 2>&1)
grep -q 'prs/tool/feat-a.md: its PR is posted (https://github.com/someone/tool/pull/7): archive the draft' <<<"$out" ||
  fail "a posted draft without branch: in its frontmatter is found by its file name, and archived ($out)"
# The closed requests past the kept days go, the open and the recent ones stay; --check only counts them.
requests=$p/.ws/agents/requests/kp-topic
mkdir -p "$requests"
git config -f "$p/.ws/config" claude.requests-kept-days 2
request() { printf -- '---\nfor: kp:topic\nstate: %s\n%s\n---\nwork\n' "$2" "$3" >"$requests/$1.md"; }
request 20200101T000000Z-aaaa done 'done: 2020-01-02T00:00:00Z'
request 20200101T000000Z-bbbb pending ''
request "$(date -u +%Y%m%dT%H%M%SZ)-cccc" declined "declined: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
out=$(hkp --check)
grep -q '1 closed request(s) past 2 day(s) to delete' <<<"$out" || fail "--check counts the old closed request ($out)"
[[ -f $requests/20200101T000000Z-aaaa.md ]] || fail '--check deleted a request'
hkp >/dev/null
[[ -f $requests/20200101T000000Z-aaaa.md ]] && fail 'the old closed request is deleted'
[[ $(find "$requests" -name '*.md' | wc -l) == 2 ]] || fail 'the open and the recent closed requests stay'
((status)) || echo '   --check, the fixes (manifest sync, COLCON_IGNORE, claudeMdExcludes, the mdquill root line, old closed requests), the reported problems, a clean workspace, kind packages, isolated and a posted draft checked'
exit $status
