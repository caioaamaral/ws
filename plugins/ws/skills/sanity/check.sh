#!/usr/bin/env bash
# Sanity check of what ~/ws depends on, across every workspace. Read-only: changes nothing.
#
# Part 1 runs the existing checks: `ws ci --all` and `ws housekeeping --check --no-gh` in each workspace of `ws ls`
# and `ws ci --tooling` for the ws package. Part 2 probes what those checks do not cover: the user-level Claude Code setup, the
# running-session files, start commands of handoffs, the folders of the .code-workspace files, paths named in the
# agent-facing text, the tooling's VS Code workspace. Prints one line per problem (`PROBLEM <area>: ...`) and a count;
# full logs go to $OUT (default ~/.local/state/ws/sanity). The mechanical half of the skill ws:sanity (SKILL.md).
# Usage: check.sh [--probes]   (--probes skips part 1, which takes a few minutes)

set -uo pipefail
WS_HOME=${WS_HOME:-$HOME/ws}
OUT=${OUT:-${XDG_STATE_HOME:-$HOME/.local/state}/ws/sanity}
CLAUDE_HOME=${CLAUDE_HOME:-$HOME/.claude}
mkdir -p "$OUT"
: >"$OUT/problems.txt"
# Called from pipelines too (subshells): the count is the file's.
problem() { echo "PROBLEM $1: $2" | tee -a "$OUT/problems.txt"; }

mapfile -t workspaces < <(ws ls | awk 'NR > 1 {print $1}')

if [[ ${1:-} != --probes ]]; then
  echo '== part 1: ws ci and ws housekeeping'
  for w in "${workspaces[@]}"; do
    ws -C "$w" ci --all >"$OUT/ci-$w.txt" 2>&1 || problem ci "$w: $(tail -1 "$OUT/ci-$w.txt")"
    ws -C "$w" housekeeping --check --no-gh >"$OUT/housekeeping-$w.txt" 2>&1 ||
      problem housekeeping "$w: $(tail -1 "$OUT/housekeeping-$w.txt")"
  done
fi

echo '== part 2: probes'

# Claude Code at user level: the links into the dotfiles, the settings the dotfiles mean to set, plugin records.
for link in "$CLAUDE_HOME"/rules/* "$CLAUDE_HOME"/skills/*; do
  [[ -L $link && ! -e $link ]] && problem user-claude "broken link $link -> $(readlink "$link")"
done
dotfiles_settings=$(ls "$WS_HOME"/*/src/dotfiles/modules/claude/settings.json 2>/dev/null | head -1)
[[ -n $dotfiles_settings ]] && python3 - "$dotfiles_settings" "$CLAUDE_HOME/settings.json" <<'EOF' | while read -r line; do problem user-claude "$line"; done
import json, sys
want, have = (json.load(open(p)) for p in sys.argv[1:])
for key, value in want.items():
    if have.get(key) != value:
        print(f'~/.claude/settings.json: {key} is {have.get(key)!r}, the dotfiles set {value!r}')
EOF
python3 - "$CLAUDE_HOME/plugins/installed_plugins.json" "$CLAUDE_HOME/plugins/known_marketplaces.json" \
  "$CLAUDE_HOME/plugins/cache" <<'EOF' | while read -r line; do problem plugins "$line"; done
import json, os, sys
installed, known, cache = sys.argv[1:]
try:
    records = json.load(open(installed)).get('plugins', {})
except OSError:
    records = {}
for plugin, entries in records.items():
    for entry in entries:
        path = entry.get('projectPath')
        if path and not os.path.isdir(os.path.join(path, '.claude')):
            print(f'{plugin}: record for {path}, which has no .claude/')
markets = set(json.load(open(known))) if os.path.exists(known) else set()
for market in sorted(os.listdir(cache)) if os.path.isdir(cache) else []:
    if market not in markets:
        print(f'cache/{market}/: marketplace not registered')
EOF

# Running sessions: the pid is alive and is still the process that wrote the file.
for file in "$CLAUDE_HOME"/sessions/*.json; do
  [[ -f $file ]] || continue
  read -r pid start sid < <(python3 -c 'import json, sys; d = json.load(open(sys.argv[1]))
print(d["pid"], d.get("procStart", "-"), d.get("sessionId", "?"))' "$file")
  if [[ ! -r /proc/$pid/stat ]]; then
    problem sessions "$file: pid $pid is dead (session ${sid:0:8})"
  elif [[ $start != - && $(sed 's/.*) //' "/proc/$pid/stat" | cut -d' ' -f20) != "$start" ]]; then
    problem sessions "$file: pid $pid was reused by $(cat "/proc/$pid/comm") (session ${sid:0:8})"
  fi
done

for w in "${workspaces[@]}"; do
  root=$(ws -C "$w" config workspace.root 2>/dev/null) || continue
  kind=$(ws -C "$w" config workspace.kind 2>/dev/null)
  [[ $kind == autoproj && ! -f $root/env.sh ]] && problem workspace "$w: no env.sh, ws activate $w fails"
  # Handoffs: their `ws claude fork <entrypoint>` must name a registered entrypoint.
  for handoff in "$root"/.claude/handoffs/*.md; do
    [[ -f $handoff ]] || continue
    grep -oE 'ws (-C [^ ]+ )?claude fork [^ `]*' "$handoff" | awk '{print $NF}' | sort -u | while read -r entry; do
      python3 -c 'import json, sys; sys.exit(sys.argv[2] not in json.load(open(sys.argv[1]))["entrypoints"])' \
        "$root/.claude/sessions.json" "$entry" 2>/dev/null ||
        problem handoff "${handoff#"$HOME"/}: forks '$entry', no such entrypoint in $w"
    done
  done
  # The .code-workspace folders exist.
  for cw in "$root"/*.code-workspace; do
    [[ -f $cw ]] || continue
    python3 -c 'import json, os, re, sys
text = re.sub(r"^\s*//.*$", "", open(sys.argv[1]).read(), flags=re.M)
for f in json.loads(re.sub(r",(\s*[}\]])", r"\1", text)).get("folders", []):
    path = os.path.normpath(os.path.join(os.path.dirname(sys.argv[1]), os.path.expanduser(f["path"])))
    os.path.exists(path) or print(path)' "$cw" | while read -r missing; do
      problem workspace "${cw#"$HOME"/}: folder $missing does not exist"
    done
  done
done

# The tooling's VS Code workspace lists every workspace, and its folder settings hide them from the tooling folder.
tooling_cw=$WS_HOME/ws.code-workspace
if [[ ! -f $tooling_cw ]]; then
  problem tooling "$tooling_cw missing"
else
  for w in "${workspaces[@]}"; do
    [[ $(ws -C "$w" config workspace.kind) == @(tooling|instance) ]] && continue
    rel=$(realpath --relative-to="$WS_HOME" "$(ws -C "$w" config workspace.root)")
    grep -q "\"path\": \"$rel\"" "$tooling_cw" || problem tooling "${tooling_cw#"$HOME"/}: no folder for $w ($rel)"
    grep -q "\"$rel\": true" "$WS_HOME/.vscode/settings.json" 2>/dev/null ||
      problem tooling "~/ws/.vscode/settings.json: files.exclude does not hide $rel from the tooling folder"
  done
fi

# Absolute ~/ paths named in the agent-facing text (CLAUDE.md, rules, handoffs, skills) exist.
{
  find "$WS_HOME" -maxdepth 4 \( -name CLAUDE.md -o -path '*/.claude/rules/*.md' -o -path '*/.claude/handoffs/*.md' \
    -o -name SKILL.md \) -not -path '*/src/*' -not -path '*/archived/*' -not -path '*/scratchpads/*'
  find -L "$CLAUDE_HOME/rules" "$CLAUDE_HOME/skills" -name '*.md' -not -path '*/synced/*' 2>/dev/null
} | sort -u | while read -r doc; do
  grep -on '~/[A-Za-z0-9_./-]*[A-Za-z0-9_]' "$doc" | while IFS=: read -r line path; do
    [[ $path == *'<'* || $path == *'*'* ]] && continue
    [[ -e ${path/#\~/$HOME} ]] || problem paths "${doc#"$HOME"/}:$line: $path does not exist"
  done
done

problems=$(wc -l <"$OUT/problems.txt")
echo "== $problems problem(s); logs in ${OUT#"$HOME"/}"
((problems == 0))
