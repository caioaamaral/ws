#!/usr/bin/env bash
# Checks every mermaid diagram in Markdown (.md) and Mermaid (.mmd) files by rendering it with
# the official Mermaid CLI, reporting file:line and the parser error of each broken one.
#
# Usage: linters/mermaid.sh [--show] [--out DIR] [FILE_OR_DIR...]    (default: current directory)
#   --show     also keep a PNG of every diagram that renders, and open them
#   --out DIR  where --show writes the PNGs (default: a new directory under /tmp)
# Exits 1 if any diagram fails, 2 if the Mermaid CLI is missing.

set -euo pipefail
source "$(dirname "$(readlink -f "$0")")/../lib/mermaid.sh"

show=false
out=""
while [[ $# -gt 0 ]]; do
  case $1 in
    --show) show=true; shift ;;
    --out) out=$2; shift 2 ;;
    -h|--help) sed -n '2,9p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    --) shift; break ;;
    -*) echo "lint-mermaid: unknown option $1" >&2; exit 2 ;;
    *) break ;;
  esac
done
[[ $# -eq 0 ]] && set -- .

mermaid_init
if $show; then
  out=${out:-$(mktemp -d /tmp/mermaid-check.XXXXXX)}
  mkdir -p "$out"
fi

mapfile -t files < <(
  for target in "$@"; do
    if [[ -d $target ]]; then
      find "$target" \( -name .git -o -name build -o -name install -o -name node_modules \) -prune \
        -o -type f \( -name '*.md' -o -name '*.mmd' \) -print
    else
      echo "$target"
    fi
  done | sort -u
)

checked=0
failed=0
images=()

for file in "${files[@]}"; do
  mapfile -t blocks < <(mermaid_blocks "$file")
  for entry in "${blocks[@]}"; do
    line=${entry%%:*}
    source=${entry#*:}
    checked=$((checked + 1))

    if $show; then
      output="$out/$(mermaid_image_name "$file" "$line")"
    else
      output="$MERMAID_WORK/out.svg"
    fi

    if mermaid_render "$source" "$output"; then
      $show && images+=("$output")
    else
      failed=$((failed + 1))
      echo "FAIL $file:$line"
      mermaid_error
    fi
  done
done

echo "lint-mermaid: $checked diagram(s), $failed failed"
if $show && [[ ${#images[@]} -gt 0 ]]; then
  printf '%s\n' "${images[@]}"
  mermaid_open "${images[@]}"
fi
[[ $failed -eq 0 ]]
