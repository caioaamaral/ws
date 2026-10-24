#!/usr/bin/env bash
# Sessions running alongside, through the command: `ws claude scope` (--paths adds, --drop-paths removes, --set-paths
# replaces, --reset-paths), `fork --handoff`, and the done state (`scope --done` archiving the handoff with its
# mdquill row, `prune --done`). Overlap, bounds, the reminder, the peers and the hooks are specs:
# tests/unit/test_claude_peers.py.
set -uo pipefail
ws=$WS_TOOL/bin/ws
[[ -f $ws ]] || { echo "   missing $ws"; exit 1; }
sandbox=$(mktemp -d)
trap 'rm -rf "$sandbox"' EXIT
mkdir -p "$sandbox/.claude/rules" "$sandbox/.claude/handoffs" "$sandbox/bin" "$sandbox/state"
cp "$CI_DIR/lib/fake-claude" "$sandbox/bin/claude"
# mdquill: retrack only, noted in retracked, so no real table of documents is ever read or written.
printf '#!/bin/sh\n[ "$1" = retrack ] && echo "$2 $3" >>"${0%%/bin/*}/retracked"\n' >"$sandbox/bin/mdquill"
chmod +x "$sandbox/bin/mdquill"
mkdir -p "$sandbox/.ws" && git config -f "$sandbox/.ws/config" workspace.name ws
# Every input ws claude resolves a workspace from points at the sandbox; never at a real workspace.
export PATH=$sandbox/bin:$PATH XDG_STATE_HOME=$sandbox/state WS_TARGET=$sandbox WS_ACTIVE=$sandbox WS_ROOT=$sandbox
unset CLAUDE_PROJECT_DIR
cd "$sandbox" || exit 1

# The made-up workspace: a package rule, a handoff, the entrypoints and forks. Overlap, bounds, the peers across
# workspaces and the hooks' change detection are specs (tests/unit/test_claude_peers.py); this job runs the commands.
(root=$sandbox; cat >"$root/.claude/rules/pkg.md" <<'MD'
---
paths:
  - "src/pkg/**"
  - "plans/pkg/**"
---
# pkg
MD
printf '# Handoff: do the job\n\nbody, [the plan](../../plans/x.md)\n' >"$root/.claude/handoffs/job.md"
cat >"$root/.claude/sessions.json" <<'JSON'
{"entrypoints": {"ws": {"id": "e-ws", "scope": "workspace"}, "ws/pkg": {"id": "e-pkg", "scope": "pkg"}},
 "forks": {"f-bare": {"name": "ws:bare", "entrypoint": "ws"},
           "f-goal": {"name": "pkg:goal", "entrypoint": "ws/pkg", "goal": "a goal"},
           "f-full": {"name": "ws:full", "entrypoint": "ws", "goal": "docs work", "paths": ["docs/**"]},
           "f-other": {"name": "ws:other", "entrypoint": "ws", "goal": "elsewhere", "paths": ["src/other/**"]}}}
JSON
)
status=0

mc() { python3 "$ws" claude "$@"; }
fail() { echo "   FAIL: $*"; status=1; }
CLAUDE_CODE_SESSION_ID=f-bare mc scope --goal 'new goal' --set-paths 'src/x/**' >/dev/null || fail 'scope sets goal and paths'
bounds() { python3 -c 'import json,sys; print(" ".join(json.load(open(sys.argv[1]))["forks"]["f-bare"].get("paths", [])))' \
  "$sandbox/.claude/sessions.json"; }
python3 -c 'import json,sys; f=json.load(open(sys.argv[1]))["forks"]["f-bare"]; sys.exit(f["goal"]!="new goal" or f["paths"]!=["src/x/**"])' \
  "$sandbox/.claude/sessions.json" || fail 'scope wrote the registry'
# Issue ws 0003: --paths adds, --drop-paths removes, --set-paths replaces, and the output says what changed.
out=$(CLAUDE_CODE_SESSION_ID=f-bare mc scope --paths 'plans/x/**' 'src/x/**')
[[ $(bounds) == 'src/x/** plans/x/**' ]] || fail "scope --paths adds to the bounds (got $(bounds))"
grep -qx 'added: plans/x/\*\*' <<<"$out" || fail 'scope --paths reports what it added'
out=$(CLAUDE_CODE_SESSION_ID=f-bare mc scope --drop-paths 'src/x/**')
[[ $(bounds) == 'plans/x/**' ]] || fail "scope --drop-paths removes a bound (got $(bounds))"
grep -qx 'removed: src/x/\*\*' <<<"$out" || fail 'scope --drop-paths reports what it removed'
CLAUDE_CODE_SESSION_ID=f-bare mc scope --drop-paths 'docs/**' >/dev/null 2>&1 && fail 'scope --drop-paths refuses a glob not in the bounds'
CLAUDE_CODE_SESSION_ID=f-bare mc scope --drop-paths 'plans/x/**' >/dev/null 2>&1 && fail 'scope --drop-paths refuses to leave no bounds'
out=$(CLAUDE_CODE_SESSION_ID=f-bare mc scope --set-paths 'docs/**')
[[ $(bounds) == 'docs/**' ]] || fail "scope --set-paths replaces the bounds (got $(bounds))"
grep -q 'removed: plans/x/\*\*' <<<"$out" && grep -q 'added: docs/\*\*' <<<"$out" || fail 'scope --set-paths reports both'
CLAUDE_CODE_SESSION_ID=f-bare mc scope --set-paths a --paths b >/dev/null 2>&1 && fail 'scope: --set-paths refuses --paths'
CLAUDE_CODE_SESSION_ID=f-bare mc scope --set-paths 'src/x/**' --reset-paths >/dev/null 2>&1 && fail 'scope: --set-paths and --reset-paths exclude each other'
CLAUDE_CODE_SESSION_ID=f-bare mc scope --set-paths 'src/x/**' >/dev/null
CLAUDE_CODE_SESSION_ID=f-bare mc scope --reset-paths | grep -q 'bounds: \*\*' || fail 'scope --reset-paths'
mc scope ws >/dev/null 2>&1 && fail 'scope refuses an entrypoint'
out=$(mc fork ws job --handoff .claude/handoffs/job.md </dev/null)
grep -q 'Read `.claude/handoffs/job.md` and follow it.' <<<"$out" || fail 'fork --handoff sends the first message'
python3 -c 'import json,sys; r=json.load(open(sys.argv[1])); sys.exit(not any(f.get("goal")=="do the job" and f.get("handoff") for f in r["forks"].values()))' \
  "$sandbox/.claude/sessions.json" || fail 'fork --handoff takes the goal from the title'
job=$(python3 -c 'import json,sys; r=json.load(open(sys.argv[1])); print(next(i for i, f in r["forks"].items() if f.get("handoff")))' \
  "$sandbox/.claude/sessions.json")
# A done document is archived, never deleted: scope --done moves the handoff and adds its row.
CLAUDE_CODE_SESSION_ID=$job mc scope --done | grep -q 'archived the handoff to archived/.claude/handoffs/job.md' \
  || fail 'scope --done reports the archived handoff'
[[ -e $sandbox/.claude/handoffs/job.md ]] && fail 'scope --done moves the handoff away'
grep -qF '](../../../plans/x.md)' "$sandbox/archived/.claude/handoffs/job.md" \
  || fail 'scope --done archives the handoff with its links one level deeper'
grep -q '^| \[job\](.claude/handoffs/job.md): do the job | handoff | ' "$sandbox/archived/README.md" \
  || fail 'scope --done adds the handoff row to archived/README.md'
grep -qx "$sandbox/.claude/handoffs/job.md $sandbox/archived/.claude/handoffs/job.md" "$sandbox/retracked" 2>/dev/null \
  || fail "scope --done moves the handoff's row in mdquill's table (mdquill retrack)"
mc scope ws --done >/dev/null 2>&1 && fail 'scope --done refuses an entrypoint'
CLAUDE_CODE_SESSION_ID=$job mc scope --goal again | grep -q done && fail 'a new goal clears done'
CLAUDE_CODE_SESSION_ID=$job mc scope --done >/dev/null
mc prune --done -y | grep -q 'deleted 1 sessions' || fail 'prune --done deletes the done fork'
python3 -c 'import json,sys; sys.exit(sys.argv[2] in json.load(open(sys.argv[1]))["forks"])' \
  "$sandbox/.claude/sessions.json" "$job" || fail 'prune --done drops it from the registry'
# An mdquill that fails, or cannot run at all: the archive is whole (file, index row, done state), and the warning
# says its sentence once.
mv "$sandbox/bin/mdquill" "$sandbox/mdquill.ok"
for broken in fails cannot-run; do
  if [[ $broken == fails ]]; then
    printf '#!/bin/sh\necho "mdquill: outside every scope" >&2\nexit 1\n' >"$sandbox/bin/mdquill"
  else
    printf '#!/nonexistent/sh\n' >"$sandbox/bin/mdquill"
  fi
  chmod +x "$sandbox/bin/mdquill"
  printf '# Handoff: %s job\n' "$broken" >"$sandbox/.claude/handoffs/$broken.md"
  mc fork ws "$broken" --handoff ".claude/handoffs/$broken.md" </dev/null >/dev/null
  id=$(python3 -c 'import json,sys; r=json.load(open(sys.argv[1])); print(next(i for i, f in r["forks"].items() if f.get("handoff", "").endswith(sys.argv[2])))' \
    "$sandbox/.claude/sessions.json" "/$broken.md")
  # PATH without the user's folders: a script that cannot run sends the search on to the next mdquill on PATH.
  err=$(PATH=$sandbox/bin:/usr/bin:/bin CLAUDE_CODE_SESSION_ID=$id mc scope --done 2>&1 >/dev/null) || fail "scope --done with an mdquill that $broken exits 0"
  [[ -f $sandbox/archived/.claude/handoffs/$broken.md ]] && grep -q "^| \[$broken\](" "$sandbox/archived/README.md" ||
    fail "scope --done with an mdquill that $broken still archives the handoff and adds its row"
  [[ $(grep -c "did not follow it" <<<"$err") == 1 && $(grep -o "did not follow it" <<<"$err" | wc -l) == 1 ]] ||
    fail "scope --done with an mdquill that $broken warns once: $err"
  python3 -c 'import json,sys; sys.exit(json.load(open(sys.argv[1]))["forks"][sys.argv[2]].get("status") != "done")' \
    "$sandbox/.claude/sessions.json" "$id" || fail "scope --done with an mdquill that $broken marks the fork done"
done
mv "$sandbox/mdquill.ok" "$sandbox/bin/mdquill"

((status)) || echo '   scope, fork --handoff and done checked'
exit $status
