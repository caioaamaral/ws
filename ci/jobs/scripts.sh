#!/usr/bin/env bash
# The shared scripts parse, are executable, answer --help, and are listed in scripts/README.md; `ws bootstrap` in a
# sandbox HOME makes the links (~/.local/bin/ws, lint-markdown, lint-mermaid, render-mermaid; the completion in
# bash-completion's user folder), they run, and a second run changes nothing. The eval harness's guards pass their
# test (claude/eval/test-guards.py), and a run's files go where they should (claude/eval/test-results.py).
set -uo pipefail
status=0
fail() { echo "   FAIL: $*"; status=1; }
cd "$WS_TOOL/scripts" || exit 1
for script in $(find . -type f \( -name '*.sh' -o -name '*.py' \) -not -path '*/__pycache__/*' | sed 's|^\./||' | sort); do
  case $script in
    *.py) python3 -m py_compile "$script" 2>/dev/null || fail "$script compiles" ;;
    *) bash -n "$script" || fail "$script parses" ;;
  esac
  [[ $script == lib/* ]] && continue   # sourced helpers
  [[ -x $script ]] || fail "$script is not executable"
  "./$script" --help >/dev/null 2>&1 || fail "$script --help"
  grep -q "\`$script\`" README.md || fail "$script is not in scripts/README.md"
done
out=$(./claude/eval/test-guards.py 2>&1) || fail "claude/eval/test-guards.py: the cost guards of session-eval.py
$out"
out=$(./claude/eval/test-results.py 2>&1) || fail "claude/eval/test-results.py: a run's files in session-eval.py
$out"
find . -name __pycache__ -type d -exec rm -rf {} + 2>/dev/null

sandbox=$(mktemp -d)
trap 'rm -rf "$sandbox"' EXIT
home=$sandbox/home
mkdir -p "$home"
sb() { env -i HOME="$home" PATH="$home/.local/bin:/usr/bin:/bin" "$@"; }
sb "$WS_TOOL/bin/ws" bootstrap >"$sandbox/first" 2>&1 || { fail "ws bootstrap: $(cat "$sandbox/first")"; }
declare -A links=(
  [.local/bin/ws]=$WS_TOOL/bin/ws
  [.local/bin/lint-markdown]=$WS_TOOL/scripts/linters/markdown.py
  [.local/bin/lint-mermaid]=$WS_TOOL/scripts/linters/mermaid.sh
  [.local/bin/render-mermaid]=$WS_TOOL/scripts/render/mermaid.sh
  [.local/share/bash-completion/completions/ws]=$WS_TOOL/lib/ws/completion.bash
  [.local/share/bash-completion/completions/wcd]=$WS_TOOL/lib/ws/completion.bash
)
for link in "${!links[@]}"; do
  [[ -L $home/$link && $(readlink -f "$home/$link") == "$(readlink -f "${links[$link]}")" ]] ||
    fail "ws bootstrap: ~/$link -> ${links[$link]}"
done
for name in lint-markdown lint-mermaid render-mermaid; do
  sb "$name" --help >/dev/null 2>&1 || fail "$name --help (through the link on PATH)"
done
printf '# t\n\n[x](#t)\n' >"$sandbox/t.md"
sb lint-markdown "$sandbox/t.md" | grep -q '0 problem' || fail 'lint-markdown runs through its link'
mkdir -p "$sandbox/x/out/1" "$sandbox/x/forms"
printf '[x](gone.md)\n' >"$sandbox/x/out/1/doc.md"
printf '[x](#gone)\n\n# a\n\n### b\n' >"$sandbox/x/forms/f.md"
printf 'skip out/*\nno-links forms/*\n' >"$sandbox/x/.lint-markdown"
[[ $(sb lint-markdown "$sandbox/x") == *'heading skips'*'1 file(s), 1 problem(s), 1 skipped'* ]] ||
  fail 'lint-markdown: .lint-markdown skips a file, and no-links keeps the other checks'
printf 'drop out/*\n' >"$sandbox/x/.lint-markdown"
sb lint-markdown "$sandbox/x" >/dev/null 2>&1 && fail 'lint-markdown: a wrong .lint-markdown line stops it'
sb ws help >/dev/null 2>&1 || fail 'ws on PATH through ~/.local/bin/ws'
before=$(cd "$home" && find . -printf '%p %l\n' | sort)
sb "$WS_TOOL/bin/ws" bootstrap >/dev/null 2>&1 || fail 'ws bootstrap, second run'
[[ $(cd "$home" && find . -printf '%p %l\n' | sort) == "$before" ]] || fail 'ws bootstrap is not idempotent'

((status)) || echo "   $(find . -type f \( -name '*.sh' -o -name '*.py' \) | wc -l) scripts and the ws bootstrap links checked"
exit $status
