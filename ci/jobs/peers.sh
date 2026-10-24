#!/usr/bin/env bash
# Sessions running alongside: bounds overlap, inherited vs declared bounds, the reminder while they are undeclared,
# the peer list (running sessions faked), the hooks' change detection, `ws claude scope` and `fork --handoff`, the
# done state (`scope --done`, its handoff archived with its mdquill row, left out of the peers, `prune --done`).
set -uo pipefail
wc=$WS_TOOL/lib/ws/ws-claude
[[ -f $wc ]] || { echo "   missing $wc"; exit 1; }
sandbox=$(mktemp -d)
trap 'rm -rf "$sandbox"' EXIT
mkdir -p "$sandbox/.claude/rules" "$sandbox/.claude/handoffs" "$sandbox/bin" "$sandbox/state"
cp "$CI_DIR/lib/fake-claude" "$sandbox/bin/claude"
# mdquill: retrack only, noted in retracked, so no real table of documents is ever read or written.
printf '#!/bin/sh\n[ "$1" = retrack ] && echo "$2 $3" >>"${0%%/bin/*}/retracked"\n' >"$sandbox/bin/mdquill"
chmod +x "$sandbox/bin/mdquill"
mkdir -p "$sandbox/.ws" && git config -f "$sandbox/.ws/config" workspace.name ws
# Every input ws-claude resolves a workspace from points at the sandbox; never at a real workspace.
export PATH=$sandbox/bin:$PATH XDG_STATE_HOME=$sandbox/state WS_TARGET=$sandbox WS_ACTIVE=$sandbox WS_ROOT=$sandbox
unset CLAUDE_PROJECT_DIR
cd "$sandbox" || exit 1

python3 - "$wc" <<'EOF'
import contextlib, importlib.machinery, importlib.util, io, json, os, shutil, sys, tempfile
from pathlib import Path

loader = importlib.machinery.SourceFileLoader('ws_claude', sys.argv[1])
spec = importlib.util.spec_from_loader('ws_claude', loader)
mc = importlib.util.module_from_spec(spec)
loader.exec_module(mc)
root = mc.ROOT
if str(root) != os.path.normpath(os.environ['WS_TARGET']):
    sys.exit(f'   FAIL: ws-claude resolved {root}, not the sandbox: stopping before it writes anything')
failures = []
mc.search_globs = lambda: []  # no real workspace: the checks below set their own


def check(ok, what):
    if not ok:
        failures.append(what)


# --- overlap: fixed glob prefixes, compared by path component
check(mc.overlap(['**'], ['src/a/**']), '** overlaps everything')
check(mc.overlap(['src/a/**'], ['src/a/x.md']), 'a folder overlaps a file in it')
check(not mc.overlap(['src/a/**'], ['src/b/**']), 'sibling folders do not overlap')
check(not mc.overlap(['src/ab/**'], ['src/a/**']), 'prefix by component, not by character')
check(mc.overlap(['plans/x/**', 'docs/y/**'], ['docs/**']), 'any pair overlapping is enough')

# --- registry: workspace and package entrypoints, forks with and without declarations
(root / '.claude/rules/pkg.md').write_text('---\npaths:\n  - "src/pkg/**"\n  - "plans/pkg/**"\n---\n# pkg\n')
(root / '.claude/handoffs/job.md').write_text('# Handoff: do the job\n\nbody, [the plan](../../plans/x.md)\n')
registry = {
    'entrypoints': {'ws': {'id': 'e-ws', 'scope': 'workspace'}, 'ws/pkg': {'id': 'e-pkg', 'scope': 'pkg'}},
    'forks': {
        'f-bare': {'name': 'ws:bare', 'entrypoint': 'ws'},
        'f-goal': {'name': 'pkg:goal', 'entrypoint': 'ws/pkg', 'goal': 'a goal'},
        'f-full': {'name': 'ws:full', 'entrypoint': 'ws', 'goal': 'docs work', 'paths': ['docs/**']},
        'f-other': {'name': 'ws:other', 'entrypoint': 'ws', 'goal': 'elsewhere', 'paths': ['src/other/**']},
    }}
mc.save_registry(registry)

check(mc.bounds_of('f-bare', registry)[2] == ['**'], 'a ws fork inherits **')
check(mc.bounds_of('f-goal', registry)[2] == ['src/pkg/**', 'plans/pkg/**'], "a package fork inherits the rule's paths")
check(mc.bounds_of('f-full', registry)[2] == ['docs/**'], 'declared paths win')
check(mc.bounds_of('unknown', registry)[2:] == (['**'], False), 'an unregistered session spans the workspace')

nag = mc.bounds_nag('f-bare', registry) or ''
check('goal and bounds are not declared' in nag, 'reminder names goal and bounds')
check('bounds is not declared' in (mc.bounds_nag('f-goal', registry) or ''), 'reminder names only the bounds')
check(mc.bounds_nag('f-full', registry) is None, 'no reminder once both are declared')

# --- running sessions: a live pid counts only when its start time matches the file's (pids are reused)
import tempfile
home, me = Path(tempfile.mkdtemp()), os.getpid()
(home / 'sessions').mkdir()
for sid, extra in (('live', {'procStart': mc.process_start(me)}), ('reused', {'procStart': '1'}), ('old-file', {}),
                   ('dead', {'pid': 2 ** 22 + 1})):
    (home / 'sessions' / f'{sid}.json').write_text(json.dumps({'pid': me, 'sessionId': sid, **extra}))
claude_home, mc.CLAUDE_HOME = mc.CLAUDE_HOME, home
found = sorted(mc.running_sessions())
check(found == ['live', 'old-file'], f'running: a reused or dead pid is not running (got {found})')
mc.CLAUDE_HOME = claude_home

# --- peers, with running sessions faked
running = {'f-bare': {'cwd': str(root), 'status': 'busy'}, 'f-goal': {'cwd': str(root), 'status': 'idle'},
           'f-full': {'cwd': str(root), 'status': 'busy'}, 'f-other': {'cwd': str(root), 'status': 'idle'},
           'e-ws': {'cwd': str(root)}, 'stranger': {'cwd': '/elsewhere'}}
mc.running_sessions = lambda: running
names = [p['name'] for p in mc.peers_of('f-full', registry)]
check(names == ['ws:bare'], f'docs fork sees only the ws fork (got {names})')
names = [p['name'] for p in mc.peers_of('f-bare', registry)]
check(names == ['pkg:goal', 'ws:full', 'ws:other'], f'a ws fork sees every fork, no entrypoint, no stranger (got {names})')
text, _ = mc.describe_peers('f-bare', registry)
check('goal: docs work' in text and 'bounds: docs/**' in text, 'peer lines carry goal and bounds')

# --- a workspace nested in this one (the instance holds them all): its files are outside this one's bounds
inner = root / 'inner'
check(not mc.overlap([f'{root}/**'], [f'{inner}/**'], [inner]), 'nested: ** leaves the nested workspace out')
check(mc.overlap([f'{root}/**'], [f'{root}/CLAUDE.md'], [inner]), "nested: ** still covers the outer's own files")
check(mc.overlap([f'{inner}/x/**'], [f'{inner}/x/a.md'], [inner]), 'nested: a bound named inside it still overlaps')
# Neither workspace has a group: peers come from every workspace found, not from the group.
(inner / '.ws').mkdir(parents=True)
(inner / '.ws' / 'config').write_text('[workspace]\n\tname = inner\n')
search_globs, mc.search_globs = mc.search_globs, lambda: [f'{root}/', f'{root}/*/']
running['n-bare'] = {'cwd': str(inner), 'status': 'busy'}
names = [p['name'] for p in mc.peers_of('f-bare', registry)]
check('n-bare' not in names, f'nested: an unregistered session of a nested workspace is no peer (got {names})')
(inner / '.claude').mkdir()
(inner / '.claude' / 'sessions.json').write_text(json.dumps({'entrypoints': {}, 'forks': {
    'n-bare': {'name': 'inner:bare'},
    'n-out': {'name': 'inner:out', 'goal': 'outer file', 'paths': [f'{root}/CLAUDE.md']}}}))
running['n-out'] = {'cwd': str(inner), 'status': 'busy'}
names = [p['name'] for p in mc.peers_of('f-bare', registry)]
check('inner:bare' not in names, f'nested: the ** of each side does not overlap (got {names})')
check('inner:out' in names, f"nested: a nested session bound to the outer's file is a peer (got {names})")
peer = next((p for p in mc.peers_of('f-bare', registry) if p['name'] == 'inner:out'), {})
check(peer.get('workspace') == 'inner', f'another workspace: the peer names its workspace (got {peer.get("workspace")})')
# A workspace beside this one, neither nested in the other and in no group: its session bound to our docs is a peer.
beside = Path(tempfile.mkdtemp()) / 'beside'
(beside / '.ws').mkdir(parents=True)
(beside / '.ws' / 'config').write_text('[workspace]\n\tname = beside\n')
(beside / '.claude').mkdir()
(beside / '.claude' / 'sessions.json').write_text(json.dumps({'entrypoints': {}, 'forks': {
    'b-doc': {'name': 'beside:doc', 'goal': 'our docs', 'paths': [f'{root}/docs/a.md']}}}))
mc.search_globs = lambda: [f'{root}/', f'{root}/*/', f'{beside}/']
running['b-doc'] = {'cwd': str(beside), 'status': 'idle'}
peer = next((p for p in mc.peers_of('f-full', registry) if p['name'] == 'beside:doc'), {})
check(peer.get('workspace') == 'beside', f'beside: a session of a workspace beside this one is a peer (got {peer})')
running.pop('b-doc')
mc.search_globs = lambda: [f'{root}/', f'{root}/*/']
shutil.rmtree(beside.parent)

# --- links: a bound through a link and one written to the real path name the same files
check(mc.resolve_bound('src/**') == 'src/**', 'links: a relative bound stays as written')
check(mc.resolve_bound(f'{root}/not-yet/**') == f'{root}/not-yet/**', 'links: a missing prefix stays as written')
(inner / 'real' / 'doc').mkdir(parents=True)
(root / 'docs-link').symlink_to(inner / 'real' / 'doc')
check(mc.resolve_bound(f'{root}/docs-link/**') == f'{inner}/real/doc/**', 'links: the fixed prefix is resolved')
check(mc.resolve_bound(f'{root}/docs-link/new/*.md') == f'{inner}/real/doc/new/*.md',
      'links: resolved as far as it exists, the rest kept')
check(mc.overlap([f'{root}/docs-link/**'], [f'{inner}/real/doc/a.md']), 'links: a link and its target overlap')
check(not mc.overlap([f'{root}/docs-link/**'], [f'{inner}/real/other/**']), 'links: a sibling of the target does not')
check(mc.overlap([f'{root}/**'], [f'{root}/docs-link/**'], [inner], [inner]),
      'links: the outer ** covers its own link into a nested workspace')
root_link = Path(tempfile.mkdtemp()) / 'root-link'
root_link.symlink_to(root)
check(mc.overlap([f'{root_link}/docs/**'], [f'{root}/docs/a.md']), 'links: a workspace root reached through a link')
shutil.rmtree(root_link.parent)
registry['forks']['f-link'] = {'name': 'ws:link', 'entrypoint': 'ws', 'goal': 'through the link',
                               'paths': ['docs-link/**']}
running['f-link'] = {'cwd': str(root), 'status': 'busy'}
for sid in ('n-bare', 'n-out'):
    running.pop(sid)
(inner / '.claude' / 'sessions.json').write_text(json.dumps({'entrypoints': {}, 'forks': {
    'n-doc': {'name': 'inner:doc', 'goal': 'the real folder', 'paths': ['real/doc/**']}}}))
running['n-doc'] = {'cwd': str(inner), 'status': 'busy'}
names = [p['name'] for p in mc.peers_of('f-link', registry)]
check(names == ['inner:doc', 'ws:bare'], f'links: a bound through a link meets one on the real path (got {names})')
check('ws:bare' in names, "links: a link of the outer workspace into the nested one stays the outer one's file")
names = [p['name'] for p in mc.peers_of('f-bare', registry)]
check('inner:doc' not in names, f"links: the outer ** does not reach the nested one's folder (got {names})")
text, _ = mc.describe_peers('f-link', registry)
check('`inner:doc` (busy, in the workspace inner)' in text, 'links: the start hook lists the peer through the link')
for sid in ('n-doc', 'f-link'):
    running.pop(sid)
registry['forks'].pop('f-link')
(root / 'docs-link').unlink()
mc.search_globs = search_globs


def hook(session, event):
    out = io.StringIO()
    sys.stdin = io.StringIO(json.dumps({'session_id': session, 'hook_event_name': event}))
    with contextlib.redirect_stdout(out):
        mc.cmd_peers(type('A', (), {'hook': True, 'session': None})())
    return out.getvalue()


check('additionalContext' in hook('f-full', 'SessionStart'), 'SessionStart speaks')
check(hook('f-full', 'UserPromptSubmit') == '', 'a prompt with the same peers is quiet')
check('not declared' in hook('f-bare', 'SessionStart') and 'not declared' in hook('f-bare', 'UserPromptSubmit'),
      'a prompt repeats the reminder while undeclared')
running['f-new'] = {'cwd': str(root), 'status': 'busy'}
check('changed' in hook('f-full', 'UserPromptSubmit'), 'a prompt after a new peer appears speaks')
check(hook('e-ws', 'SessionStart') == '', 'entrypoints get nothing')

# --- /rename: the live name (nameSource user) replaces the registry's on the next hook; a default name does not
running['f-other'] = {'cwd': str(root), 'status': 'idle', 'name': 'ws:renamed', 'nameSource': 'user'}
running['f-goal'] = {'cwd': str(root), 'status': 'idle', 'name': 'auto title', 'nameSource': 'auto'}
text = hook('f-bare', 'SessionStart')
forks = mc.load_registry()['forks']
check(forks['f-other']['name'] == 'ws:renamed', f'rename: registry takes the live name (got {forks["f-other"]["name"]})')
check(forks['f-goal']['name'] == 'pkg:goal', 'rename: a name the user did not give is ignored')
check('`ws:renamed`' in text and '`ws:other`' not in text, 'rename: peers see the new name')
running['f-other'] = {'cwd': str(root), 'status': 'idle', 'name': 'ws:other', 'nameSource': 'user'}
mc.sync_names(mc.load_registry())

# --- read_conf: a folder without .ws/config has an empty config (no crash)
check(mc.read_conf(Path(tempfile.mkdtemp())) == {}, 'read_conf: no .ws/config gives {}')
check(mc.read_conf(root).get('name') == 'ws', 'read_conf: workspace.name under its short name')

# --- done: a done session is no one's peer, and its own hook says only that its goal is done
done_registry = mc.load_registry()
done_registry['forks']['f-other'].update(status='done', done='2026-10-07')
mc.save_registry(done_registry)
names = [p['name'] for p in mc.peers_of('f-bare', done_registry)]
check('ws:other' not in names, f'done: a done fork is no peer (got {names})')
check('goal is done' in hook('f-other', 'UserPromptSubmit'), 'done: the hook tells a done session')
done_registry['forks']['f-other'].pop('status'); done_registry['forks']['f-other'].pop('done')
mc.save_registry(done_registry)

# --- legacy sessions: a sibling workspace whose path shares the prefix (ws/robots vs ws/robots-ue) is not one of ours
import tempfile
projects = Path(tempfile.mkdtemp())
mc.PROJECTS, mc.PROJECT_DIR = projects, projects / 'p-root'
(projects / 'p-root').mkdir()
sibling, sub = root.parent / (root.name + '-ue'), root / 'sub'
(sibling).mkdir(exist_ok=True); (sibling / '.ws').mkdir(exist_ok=True); (sibling / '.ws' / 'config').write_text('[workspace]\n\tname = sib\n'); sub.mkdir(exist_ok=True)
for folder, cwd in (('p-root-ue', sibling), ('p-root-sub', sub)):
    (projects / folder).mkdir()
    (projects / folder / f'{folder}.jsonl').write_text(json.dumps(
        {'type': 'user', 'uuid': 'u1', 'cwd': str(cwd), 'timestamp': 't'}) + '\n')
found = sorted(s.id for s in mc.all_sessions(True))
check(found == ['p-root-sub'], f'legacy: subfolder kept, sibling workspace left out (got {found})')
import shutil
shutil.rmtree(sibling); shutil.rmtree(projects)

if failures:
    print('\n'.join('   FAIL: ' + f for f in failures))
    sys.exit(1)
EOF
status=$?

mc() { python3 "$wc" "$@"; }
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

((status)) || echo '   overlap, bounds, reminder, peers, hooks, scope, fork --handoff and done checked'
exit $status
