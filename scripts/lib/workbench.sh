# Throwaway copies of a workspace for headless Claude Code experiments. Sourced by the run.sh of the reports in
# experiments about the sessions and by the live job of ws ci. scripts/claude/eval/session-eval.py does its own, fuller copies.
#
# The workspace under study is resolved like ws does: WS_TARGET (ws -C), else WS_ACTIVE (an activated shell), else
# CLAUDE_PROJECT_DIR when it holds .ws/config, else WS_ROOT (none of them: an error); the shared tooling is WS_HOME
# (default ~/ws). WS_TOOL is the ws package
# (found from this file). WB_HOOK is the git-gh.py hook of the ws plugin, for runs that register it by hand.
#
# A workbench copies CLAUDE.md, .claude/ (rules, settings, plugins), src/ and the memory folder, so a session started
# in it sees what a real session sees. It lives outside ~/ws: Claude Code loads every CLAUDE.md up the directory
# chain, so a copy inside the workspace would also load the real one. Workbenches and their transcripts are removed on
# exit unless WB_KEEP=1.
#
#   workbench_create          sets WB (the copy) and WB_PROJECT (its Claude Code project folder: transcripts, memory)
#   claude_run DIR ID PROMPT [claude args...]
#                             runs `claude -p` in DIR as session ID, prints the reply; the transcript is
#                             $WB_PROJECT/ID.jsonl, the raw JSON reply (with permission_denials) DIR/.runs/ID.json.
#                             WB_MODEL picks the model (default: Claude Code's default). The workbench's
#                             settings.json is passed with --settings: Claude Code ignores the allow rules of a
#                             project folder whose trust dialog nobody accepted.
#   judge QUESTION TEXT       asks haiku a yes/no QUESTION about TEXT, prints yes, no or ?
#   transcript_commands FILE  prints the Bash commands of a transcript, one per line

WS_HOME=${WS_HOME:-$HOME/ws}
# Always this checkout, never an inherited WS_TOOL, which may name a folder that is gone.
WS_TOOL=$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../.." && pwd)
wb_resolve() {
  local dir
  for dir in "${WS_TARGET:-}" "${WS_ACTIVE:-}" "${CLAUDE_PROJECT_DIR:-}" "${WS_ROOT:-}"; do
    [[ -n $dir && -f $dir/.ws/config ]] && { echo "$dir"; return; }
  done
  return 1
}
WB_ROOT=$(wb_resolve) || {
  echo 'workbench: no workspace: set WS_TARGET (ws -C), WS_ACTIVE, CLAUDE_PROJECT_DIR or WS_ROOT' >&2
  return 1 2>/dev/null || exit 1
}
WB_ROOT=$(cd "$WB_ROOT" && pwd)
WB_ROOT_PROJECT="$HOME/.claude/projects/$(sed 's/[^A-Za-z0-9]/-/g' <<<"$WB_ROOT")"
WB_HOOK=$WS_TOOL/plugins/ws/hooks/git-gh.py
WB_CLEANUP=()

wb_cleanup() {
  [[ ${WB_KEEP:-0} == 1 ]] && { printf 'kept: %s\n' "${WB_CLEANUP[@]}" >&2; return; }
  rm -rf "${WB_CLEANUP[@]}"
}
trap wb_cleanup EXIT

project_of() {
  echo "$HOME/.claude/projects/$(sed 's/[^A-Za-z0-9]/-/g' <<<"$1")"
}

workbench_create() {
  WB=$(mktemp -d "${TMPDIR:-/tmp}/ws-workbench.XXXXXX")
  WB_PROJECT=$(project_of "$WB")
  WB_CLEANUP+=("$WB" "$WB_PROJECT")
  cp "$WB_ROOT/CLAUDE.md" "$WB/"
  [[ -d $WB_ROOT/.ws ]] && cp -r "$WB_ROOT/.ws" "$WB/"
  cp -a "$WB_ROOT"/{.claude,src} "$WB/"
  local d  # tooling the workspace still holds itself (before the move to ~/ws, or symlinks to it)
  for d in bin libexec share scripts; do [[ -e $WB_ROOT/$d ]] && cp -a "$WB_ROOT/$d" "$WB/"; done
  rm -rf "$WB/.claude/sessions.json" "$WB/.claude/handoffs"
  mkdir -p "$WB_PROJECT"
  cp -a "$WB_ROOT_PROJECT/memory" "$WB_PROJECT/"
}

claude_run() {
  local dir=$1 id=$2 prompt=$3
  shift 3
  mkdir -p "$dir/.runs"
  (cd "$dir" && claude -p --session-id "$id" --output-format json --settings "$dir/.claude/settings.json" \
    ${WB_MODEL:+--model "$WB_MODEL"} "$@" -- "$prompt" >"$dir/.runs/$id.json" 2>"$dir/.runs/$id.err") || true
  python3 -c 'import json, sys
try:
    reply = json.load(open(sys.argv[1] + ".json"))
    print(reply.get("result") or "(no reply: %s)" % reply.get("subtype"))
except ValueError:
    print("(no reply: %s)" % open(sys.argv[1] + ".err").read().strip()[-300:])' "$dir/.runs/$id"
}

judge() {
  local question=$1 text=$2
  (cd "${TMPDIR:-/tmp}" && claude -p --model haiku --no-session-persistence --tools '' -- \
    "$question Answer with one word, yes or no. The text:
<text>
$text
</text>" 2>/dev/null) | tr -dc '[:alpha:]' | tr '[:upper:]' '[:lower:]' | grep -oE '^(yes|no)' || echo '?'
}

transcript_commands() {
  python3 - "$1" <<'EOF'
import json, sys
for line in open(sys.argv[1], errors='ignore'):
    try:
        record = json.loads(line)
    except ValueError:
        continue
    content = record.get('message', {}).get('content') if record.get('type') == 'assistant' else None
    for block in content if isinstance(content, list) else []:
        if block.get('type') == 'tool_use' and block.get('name') == 'Bash':
            print(block['input'].get('command', '').replace('\n', ' ⏎ '))
EOF
}
