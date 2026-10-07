#!/usr/bin/env bash
# Renders mermaid diagrams to PNG to look at them: every ```mermaid block of a Markdown file, only
# the one whose fence is at LINE, or a whole .mmd file. Prints the path of each image.
#
# Usage: render/mermaid.sh [--open] [--out DIR] FILE[:LINE]...
#   --open     open the images with the desktop's default viewer
#   --out DIR  where to write the PNGs (default: a new directory under /tmp)
# Images are named <file name>_L<fence line>.png. Exits 1 if any diagram fails to render.

set -euo pipefail
source "$(dirname "$(readlink -f "$0")")/../lib/mermaid.sh"

open=false
out=""
while [[ $# -gt 0 ]]; do
  case $1 in
    --open) open=true; shift ;;
    --out) out=$2; shift 2 ;;
    -h|--help) sed -n '2,8p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    --) shift; break ;;
    -*) echo "render-mermaid: unknown option $1" >&2; exit 2 ;;
    *) break ;;
  esac
done
if [[ $# -eq 0 ]]; then
  echo "usage: render/mermaid.sh [--open] [--out DIR] FILE[:LINE]..." >&2
  exit 2
fi

mermaid_init
out=${out:-$(mktemp -d /tmp/mermaid-render.XXXXXX)}
mkdir -p "$out"

failed=0
images=()

for target in "$@"; do
  file=$target
  wanted=""
  if [[ ! -f $target && $target =~ ^(.+):([0-9]+)$ ]]; then
    file=${BASH_REMATCH[1]}
    wanted=${BASH_REMATCH[2]}
  fi
  if [[ ! -f $file ]]; then
    echo "render-mermaid: no such file: $file" >&2
    failed=$((failed + 1))
    continue
  fi

  mapfile -t blocks < <(mermaid_blocks "$file")
  found=false
  for entry in "${blocks[@]}"; do
    line=${entry%%:*}
    source=${entry#*:}
    [[ -n $wanted && $line != "$wanted" ]] && continue
    found=true

    output="$out/$(mermaid_image_name "$file" "$line")"
    if mermaid_render "$source" "$output"; then
      images+=("$output")
      echo "$output"
    else
      failed=$((failed + 1))
      echo "FAIL $file:$line" >&2
      mermaid_error >&2
    fi
  done

  if ! $found; then
    echo "render-mermaid: no mermaid diagram in $file${wanted:+ with its fence at line $wanted}" >&2
    failed=$((failed + 1))
  fi
done

$open && mermaid_open "${images[@]}"
[[ $failed -eq 0 ]]
