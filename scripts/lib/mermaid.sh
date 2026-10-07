# Helpers shared by linters/mermaid.sh and render/mermaid.sh; source it, do not run it.

# Sets MMDC (the Mermaid CLI command) and MERMAID_WORK (a temporary directory removed on exit).
mermaid_init() {
  if command -v mmdc >/dev/null 2>&1; then
    MMDC=(mmdc)
  elif [[ -x $HOME/.local/bin/mmdc ]]; then
    MMDC=("$HOME/.local/bin/mmdc")
  else
    echo "$(basename "$0"): the Mermaid CLI (mmdc) is not installed; install it: npm install -g --prefix ~/.local @mermaid-js/mermaid-cli@11 (needs nodejs and npm)" >&2
    exit 2
  fi

  MERMAID_WORK=$(mktemp -d)
  trap 'rm -rf "$MERMAID_WORK"' EXIT
  echo '{"args": ["--no-sandbox"]}' >"$MERMAID_WORK/puppeteer.json"
}

# Renders one diagram source to an .svg or .png (from the output's extension); the CLI log goes
# to $MERMAID_WORK/log. Returns the CLI's status.
mermaid_render() {
  local source=$1 output=$2
  local options=(--quiet -p "$MERMAID_WORK/puppeteer.json" -i "$source" -o "$output")
  [[ $output == *.png ]] && options+=(--scale 2 --backgroundColor white)
  "${MMDC[@]}" "${options[@]}" >"$MERMAID_WORK/log" 2>&1
}

# Prints the CLI error of the last mermaid_render, without the stack trace, indented.
mermaid_error() {
  grep -v -e '^\s*at ' -e '(https\?://' -e '^\s*$' "$MERMAID_WORK/log" | sed 's/^/  /'
}

# Prints "LINE:SOURCE" for every diagram in a file: each ```mermaid block of a Markdown file,
# written to its own .mmd under $MERMAID_WORK (LINE is the fence line), or "1:FILE" for a .mmd.
mermaid_blocks() {
  local file=$1
  if [[ $file == *.mmd ]]; then
    echo "1:$file"
    return
  fi

  MERMAID_FILE_INDEX=$((${MERMAID_FILE_INDEX:-0} + 1))
  awk -v prefix="$MERMAID_WORK/block${MERMAID_FILE_INDEX}_" '
    /^[[:space:]]*```mermaid[[:space:]]*$/ { inside = 1; n++; out = prefix n ".mmd"; printf "" > out; print NR ":" out; next }
    inside && /^[[:space:]]*```[[:space:]]*$/ { inside = 0; close(out); next }
    inside { print > out }
  ' "$file"
}

# Prints the image name for the diagram of FILE at LINE: <file name without extension>_L<line>.png
mermaid_image_name() {
  local file=$1 line=$2 name
  name=$(basename "$file")
  echo "${name%.*}_L${line}.png"
}

# Opens images with the desktop's default viewer, or says where they are when there is none.
mermaid_open() {
  [[ $# -eq 0 ]] && return
  if command -v xdg-open >/dev/null 2>&1 && [[ -n ${DISPLAY:-}${WAYLAND_DISPLAY:-} ]]; then
    for image in "$@"; do
      xdg-open "$image" >/dev/null 2>&1 &
    done
  else
    echo "$(basename "$0"): no display to open the images on; they are in $(dirname "$1")" >&2
  fi
}
