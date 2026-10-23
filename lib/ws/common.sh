# shellcheck shell=bash
# Shared helpers of the ws commands; source it from bash (it sets no shell options).
#
#   ws_conf <root> <key>       a key of <root>/.ws/config (git config -f ... --get); empty when unset
#   ws_is_workspace <dir>      true when <dir> holds .ws/config
#   ws_search_globs            the folders searched for workspaces (ws.search of the global config, one per line)
#   ws_list                    every workspace root, one per line
#   ws_find <name-or-path>     prints a workspace root: a path holding .ws/config, else the workspace of that name
#   ws_resolve                 prints the target workspace root: WS_TARGET (ws -C), else WS_ACTIVE, else
#                              CLAUDE_PROJECT_DIR when it holds .ws/config; fails when none
#   ws_require [<cmd>]         sets WS_TARGET (not exported) from ws_resolve, or fails with the "no active workspace" line
#   ws_base_env_save/_restore  the environment from before any workspace, for `ws activate` (below)
#   ws_wcd_function <ws>       prints the wcd shell function
#   ws_instance_conf <key>     a key of the instance's config, $WS_HOME/.ws/config; empty when unset
#   ws_lookup scope|order      the instance's lookup policy (lookup.scope, lookup.order), with its defaults
#   ws_containing <dir>        prints the workspace holding <dir> (walking up), not the instance; fails when none
#   ws_scope_root <dir>        the workspace whose roles and templates apply to a document going in <dir>, by
#                              lookup.scope: the one holding <dir>, or the session's (ws_resolve); fails when none
#   ws_roles [<ws>]            the role names, of the instance and of workspace <ws>, one per line
#   ws_role_get <role> <key> [<ws>]  a key of a role: the workspace's or the instance's, by lookup.order and final
#   ws_template_dirs <role> [<ws>]   the template folders of a role, the one that wins first: <ws>/templates/<role>,
#                              $WS_HOME/templates/<role> (by lookup.order and final), then the built-in
#   ws_template <role> [<ws>]  the first of those folders that exists; fails when none
#   ws_copy_template <template> <dest> <kind> <name> <dry> <sed script>
#                              copies a template folder into <dest>, never overwriting a file (the rules below)
#   ws_valid_name <name>       true for a workspace or package name: lowercase letters, digits, dashes, a letter first
#   ws_listed                  the workspaces the instance lists ([workspace "<name>"]): name, path, url, tab-separated
#
# Template rules (ws_copy_template): lines between "{{#<kinds>}}" and "{{/<kinds>}}" are kept only for those kinds; a
# file named "<file>@<kinds>" is copied as <file> only for those kinds (<kinds>: one kind, or several joined by commas,
# e.g. COLCON_IGNORE@autoproj,unreal-dev); a trailing ".template" is dropped (.ws/config.template, so that ws does not
# take the template for a workspace; .gitignore.template, so that it does not ignore the template's own files);
# {{name}} in a file name is replaced; the sed script fills the placeholders in the files.
#
# A folder is a workspace iff it holds .ws/config (git-config format: workspace.name, workspace.kind,
# workspace.group). WS_TOOL is where the tool's files are (bin/, lib/, scripts/, ci/, templates/, plugins/); WS_HOME
# (default ~/ws) is where the workspaces are, searched by default (<WS_HOME>/, <WS_HOME>/*/ and <WS_HOME>/*/*/). The
# global config is ${XDG_CONFIG_HOME:-~/.config}/ws/config.
#
# The instance is WS_HOME itself, a workspace of kind instance (found by the default search like the others, the
# workspaces nested in it); its .ws/config holds the roles ([role "<name>"]: path, kind, shape, track, final) and
# the lookup policy ([lookup] scope = document|session, order = inner-first|instance-first). A workspace may add roles
# or replace a role's keys in its own .ws/config, except for a role the instance marks final, which it only extends
# (keys the instance leaves unset). A workspace with workspace.isolated = true reads nothing of the instance. The
# built-in templates are those `ws bootstrap` installs into WS_DATA/templates; ws never reads them from WS_TOOL.

# Always this checkout, never an inherited WS_TOOL, which may name a folder that is gone.
WS_TOOL=$(dirname "$(dirname "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")")")
WS_HOME=${WS_HOME:-$HOME/ws}
WS_GLOBAL_CONFIG=${WS_GLOBAL_CONFIG:-${XDG_CONFIG_HOME:-$HOME/.config}/ws/config}
WS_DATA=${WS_DATA:-${XDG_DATA_HOME:-$HOME/.local/share}/ws}

ws_is_workspace() {
  [[ -f $1/.ws/config ]]
}

ws_conf() {
  [[ -f $1/.ws/config ]] || return 0
  git config -f "$1/.ws/config" --get "$2" 2>/dev/null || true
}

ws_search_globs() {
  local globs
  globs=$(git config -f "$WS_GLOBAL_CONFIG" --get-all ws.search 2>/dev/null || true)
  if [[ -z $globs ]]; then
    printf '%s\n' "$WS_HOME/" "$WS_HOME/*/" "$WS_HOME/*/*/"
  else
    printf '%s\n' "$globs" | sed "s|^~/|$HOME/|; s|^~\$|$HOME|"
  fi
}

ws_list() {
  local glob dir seen=$'\n'
  while IFS= read -r glob; do
    [[ -n $glob ]] || continue
    # shellcheck disable=SC2086  # the glob is meant to expand
    for dir in $glob; do
      dir=${dir%/}
      [[ -d $dir ]] && ws_is_workspace "$dir" || continue
      dir=$(readlink -f "$dir")
      [[ $seen == *$'\n'"$dir"$'\n'* ]] && continue
      seen+="$dir"$'\n'
      echo "$dir"
    done
  done < <(ws_search_globs)
}

ws_find() {
  local arg=${1:-} root
  [[ -n $arg ]] || return 1
  if [[ $arg == */* || $arg == . || $arg == .. || $arg == '~'* ]]; then
    arg=${arg/#\~/$HOME}
    if [[ -d $arg ]] && ws_is_workspace "$arg"; then readlink -f "$arg"; return 0; fi
    return 1
  fi
  while IFS= read -r root; do
    if [[ $(ws_conf "$root" workspace.name) == "$arg" ]]; then echo "$root"; return 0; fi
  done < <(ws_list)
  if [[ -d $arg ]] && ws_is_workspace "$arg"; then readlink -f "$arg"; return 0; fi
  return 1
}

ws_holding() {  # ws_holding <path>: the deepest workspace that holds the path (its root, or a file or folder in it)
  local dir=${1/#\~/$HOME}
  dir=$(readlink -f "$dir") && [[ -e $dir ]] || return 1
  [[ -d $dir ]] || dir=$(dirname "$dir")
  while :; do
    if ws_is_workspace "$dir"; then echo "$dir"; return 0; fi
    [[ $dir == / ]] && return 1
    dir=$(dirname "$dir")
  done
}

ws_resolve() {
  local dir
  for dir in "${WS_TARGET:-}" "${WS_ACTIVE:-}" "${CLAUDE_PROJECT_DIR:-}"; do
    if [[ -n $dir && -d $dir ]] && ws_is_workspace "$dir"; then readlink -f "$dir"; return 0; fi
  done
  return 1
}

ws_require() {
  local cmd=${1:-${WS_COMMAND:-$(basename "$0")}}
  cmd=${cmd#ws-}
  if WS_TARGET=$(ws_resolve); then return 0; fi
  unset WS_TARGET
  echo "ws $cmd: no active workspace (ws activate <name>, or ws -C <name> $cmd ...)" >&2
  return 2
}

ws_instance_conf() {
  ws_conf "$WS_HOME" "$1"
}

_ws_isolated() {  # _ws_isolated <ws>: true when <ws> is set and reads nothing of the instance
  [[ -n ${1:-} && $(ws_conf "$1" workspace.isolated) == true ]]
}

ws_lookup() {  # ws_lookup scope|order [<ws>]
  local value=
  _ws_isolated "${2:-}" || value=$(ws_instance_conf "lookup.$1")
  case $1 in
    scope) echo "${value:-document}" ;;
    order) echo "${value:-inner-first}" ;;
  esac
}

ws_containing() {
  local dir home
  dir=$(realpath -m "$1") home=$(realpath -m "$WS_HOME")
  while [[ $dir != / && $dir != "$home" ]]; do
    if ws_is_workspace "$dir"; then echo "$dir"; return 0; fi
    dir=$(dirname "$dir")
  done
  return 1
}

ws_scope_root() {
  if [[ $(ws_lookup scope) == session ]]; then ws_resolve; else ws_containing "$1"; fi
}

ws_roles() {  # ws_roles [<ws>]
  local ws=${1:-} file
  local files=()
  _ws_isolated "$ws" || files+=("$WS_HOME/.ws/config")
  [[ -n $ws && $(realpath -m "$ws") != $(realpath -m "$WS_HOME") ]] && files+=("$ws/.ws/config")
  for file in "${files[@]}"; do
    [[ -f $file ]] || continue
    git config -f "$file" --name-only --get-regexp '^role\..*\.' 2>/dev/null | sed 's/^role\.//; s/\.[^.]*$//'
  done | awk '!seen[$0]++'
}

_ws_instance_first() {  # _ws_instance_first <role> <ws>: true when the instance's layer comes before the workspace's
  [[ $(ws_instance_conf "role.$1.final") == true || $(ws_lookup order "$2") == instance-first ]]
}

ws_role_get() {  # ws_role_get <role> <key> [<ws>]
  local role=$1 key=$2 ws=${3:-} inner='' outer=''
  if [[ -n $ws && $(realpath -m "$ws") != $(realpath -m "$WS_HOME") ]]; then inner=$(ws_conf "$ws" "role.$role.$key"); fi
  _ws_isolated "$ws" || outer=$(ws_instance_conf "role.$role.$key")
  if [[ -n $outer ]] && _ws_instance_first "$role" "$ws"; then echo "$outer"; else echo "${inner:-$outer}"; fi
}

ws_template_dirs() {  # ws_template_dirs <role> [<ws>]
  local role=$1 ws=${2:-} inner='' outer=''
  [[ -n $ws && $(realpath -m "$ws") != $(realpath -m "$WS_HOME") ]] && inner=$ws/templates/$role
  _ws_isolated "$ws" || outer=$WS_HOME/templates/$role
  if [[ -n $outer ]] && _ws_instance_first "$role" "$ws"; then
    [[ $(ws_instance_conf "role.$role.final") == true ]] && inner=
    printf '%s\n' "$outer" ${inner:+"$inner"}
  else
    printf '%s\n' ${inner:+"$inner"} ${outer:+"$outer"}
  fi
  echo "$WS_DATA/templates/$role"
}

ws_template() {  # ws_template <role> [<ws>]
  local dir
  while IFS= read -r dir; do
    [[ -d $dir ]] && { echo "$dir"; return 0; }
  done < <(ws_template_dirs "$@")
  return 1
}

# The allow rules every workspace's .claude/settings.json holds, so that sessions run the ws commands their hooks ask
# for (`ws claude brief`, `scope`...) without a question in any permission mode.
WS_ALLOW_RULES=('Bash(ws claude:*)')
# The OpenTelemetry export the receiver `claude-metrics otel` reads (127.0.0.1:4318): every API request's cost and
# tokens, including those no transcript holds. Claude Code takes them only from the user's settings or the
# environment: a project's settings may turn telemetry off, never on. `ws bootstrap` adds them to the user's settings
# (WS_CLAUDE_SETTINGS) once per machine, as metrics.telemetry in the global config records; the receiver keeps only
# the ws sessions' events.
WS_ENV=(CLAUDE_CODE_ENABLE_TELEMETRY=1 OTEL_LOGS_EXPORTER=otlp OTEL_EXPORTER_OTLP_PROTOCOL=http/json
  OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:4318 OTEL_METRICS_EXPORTER=none)
WS_CLAUDE_SETTINGS=${CLAUDE_CONFIG_DIR:-$HOME/.claude}/settings.json

# The Python both settings helpers share: a settings file read as an object (None when it is missing; exit 3, nothing
# written, when it is not a JSON object), whether a value turns telemetry off, and a write through a link to its
# target, atomic, keeping the file's mode.
WS_SETTINGS_PY='
import json, os, sys, tempfile
OFF = ("0", "false", "no", "off", "")
SEP = chr(44) + chr(32)
def read(path):
    if not os.path.exists(path):
        return None
    try:
        settings = json.load(open(path))
    except (OSError, ValueError):
        sys.exit(3)
    if not isinstance(settings, dict):
        sys.exit(3)
    return settings
def off(value):
    return value is not None and str(value).strip().lower() in OFF
def write(path, settings, mode):
    path = os.path.realpath(path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".settings.")
    with os.fdopen(fd, "w") as out:
        out.write(json.dumps(settings, indent=2, ensure_ascii=False) + "\n")
    os.chmod(tmp, os.stat(path).st_mode & 0o777 if os.path.exists(path) else mode)
    os.replace(tmp, path)
'

ws_settings() {  # ws_settings <ws>: adds the missing WS_ALLOW_RULES, and takes out the WS_ENV variables an older ws
  # wrote there with its values (ignored in a project's settings), unless the workspace turned telemetry off; keeps
  # the rest; prints ok, add, remove, or skip for a file that is not a JSON object
  python3 -c "$WS_SETTINGS_PY"'
path, count = sys.argv[1], int(sys.argv[2])
rules, env = sys.argv[3:3 + count], dict(item.split("=", 1) for item in sys.argv[3 + count:])
shown = path.replace(os.path.expanduser("~"), "~", 1)
try:
    settings = read(path) or {}
except SystemExit:
    print(f"  skip    {shown}: not a JSON object, left as it is")
    sys.exit()
permissions = settings.setdefault("permissions", {})
allow = permissions.setdefault("allow", []) if isinstance(permissions, dict) else None
if not isinstance(allow, list):
    print(f"  skip    {shown}: permissions.allow is not a list, left as it is")
    sys.exit()
missing = [rule for rule in rules if rule not in allow]
current = settings.get("env")
current = current if isinstance(current, dict) else {}
stale = [] if off(current.get("CLAUDE_CODE_ENABLE_TELEMETRY")) else \
    [key for key, value in env.items() if current.get(key) == value]
if not missing and not stale:
    print(f"  ok      {shown}")
    sys.exit()
allow.extend(missing)
for key in stale:
    del current[key]
if "env" in settings and settings["env"] == {}:
    del settings["env"]
write(path, settings, 0o644)
if missing:
    print(f"  add     {shown}: {SEP.join(missing)}")
if stale:
    print(f"  remove  {shown}: {SEP.join(stale)} (ignored in a project" + chr(39) + "s settings)")
' "$1/.claude/settings.json" "${#WS_ALLOW_RULES[@]}" "${WS_ALLOW_RULES[@]}" "${WS_ENV[@]}"
}

ws_claude_telemetry_off() {  # ws_claude_telemetry_off: true when the user's Claude Code settings turn telemetry
  # off (CLAUDE_CODE_ENABLE_TELEMETRY 0, false, no, off or empty), one of the two ways it is off with metrics.telemetry
  python3 -c "$WS_SETTINGS_PY"'
try:
    settings = read(sys.argv[1]) or {}
except SystemExit:
    sys.exit(1)
env = settings.get("env")
sys.exit(0 if isinstance(env, dict) and off(env.get("CLAUDE_CODE_ENABLE_TELEMETRY")) else 1)
' "$WS_CLAUDE_SETTINGS"
}

ws_user_telemetry() {  # ws_user_telemetry: adds the missing WS_ENV variables to the user's Claude Code settings
  # (WS_CLAUDE_SETTINGS, written through a link), keeping every value there, none when CLAUDE_CODE_ENABLE_TELEMETRY is
  # off there; prints each variable it added as <key>=<value>, one per line, and nothing else; exits 3, changing
  # nothing, when the file is not a JSON object or its env not an object
  python3 -c "$WS_SETTINGS_PY"'
path, env = sys.argv[1], dict(item.split("=", 1) for item in sys.argv[2:])
settings = read(path) or {}
current = settings.setdefault("env", {})
if not isinstance(current, dict):
    sys.exit(3)
if off(current.get("CLAUDE_CODE_ENABLE_TELEMETRY")):
    sys.exit()  # the user opt-out
unset = [key for key in env if key not in current]
if not unset:
    sys.exit()
current.update({key: env[key] for key in unset})
write(path, settings, 0o600)
print("\n".join(f"{key}={env[key]}" for key in unset))
' "$WS_CLAUDE_SETTINGS" "${WS_ENV[@]}"
}

ws_copy_template() {  # ws_copy_template <template> <dest> <kind> <name> <dry: 0|1> <sed script>
  local template=$1 dest=$2 kind=$3 name=$4 dry=$5 script=$6 file relative destination dir created=0 skipped=0
  while IFS= read -r -d '' file; do
    relative=${file#"$template"/}
    if [[ $relative =~ ^(.*)@([a-z,-]+)$ ]]; then
      [[ ,${BASH_REMATCH[2]}, == *",$kind,"* ]] || continue
      relative=${BASH_REMATCH[1]}
    fi
    relative=${relative%.template}
    relative=${relative//\{\{name\}\}/$name}
    destination=$dest/$relative
    if [[ -e $destination ]]; then
      echo "   skip   $relative (exists)"; skipped=$((skipped + 1)); continue
    fi
    if ((dry)); then echo "   create $relative"; created=$((created + 1)); continue; fi
    mkdir -p "$(dirname "$destination")"
    awk -v kind="$kind" '
      /^\{\{#[a-z,-]+\}\}$/ { block = "," substr($0, 4, length($0) - 5) ","; next }
      /^\{\{\/[a-z,-]+\}\}$/ { block = ""; next }
      block == "" || index(block, "," kind ",")' "$file" | sed "$script" >"$destination"
    [[ -x $file ]] && chmod +x "$destination"
    echo "   create $relative"; created=$((created + 1))
  done < <(find "$template" -type f -print0 | sort -z)
  # The template's folders, also those whose only file belongs to other kinds (packages/, repports/... for packages).
  while IFS= read -r -d '' dir; do
    relative=${dir#"$template"/}
    [[ -e $dest/$relative ]] && continue
    ((dry)) || mkdir -p "$dest/$relative"
    echo "   create $relative/"
  done < <(find "$template" -mindepth 1 -type d -print0 | sort -z)
  echo "   $created file(s) $( ((dry)) && echo 'to create' || echo created), $skipped skipped"
}

ws_sed_escape() {  # ws_sed_escape <text>: safe on the right of s|...|...|
  printf '%s' "$1" | sed 's/[\\|&]/\\&/g'
}

ws_valid_name() {
  [[ $1 =~ ^[a-z][a-z0-9-]*$ ]]
}

ws_listed() {
  [[ -f $WS_HOME/.ws/config ]] || return 0
  local name
  git config -f "$WS_HOME/.ws/config" --name-only --get-regexp '^workspace\..*\.path$' 2>/dev/null |
    sed 's/^workspace\.//; s/\.path$//' | while IFS= read -r name; do
      printf '%s\t%s\t%s\n' "$name" "$(ws_instance_conf "workspace.$name.path")" "$(ws_instance_conf "workspace.$name.url")"
    done
}

# The environment from before any workspace: the first `ws activate` saves it (WS_BASE_ENV, a file of NUL-separated
# NAME=value, mode 600); a later `ws activate` from that shell starts from it again, so the previous
# workspace's env.sh (PATH, LD_LIBRARY_PATH, AMENT_PREFIX_PATH...) does not leak into the next one.
_WS_BASE_SKIP='^(SHLVL|PWD|OLDPWD|_|WS_BASE_ENV|WS_BASE_RESTORED)='

ws_base_env_restore() {  # ws_base_env_restore <command> [args...]: re-exec it in the saved environment, once
  [[ -n ${WS_BASE_ENV:-} && -f $WS_BASE_ENV && -z ${WS_BASE_RESTORED:-} ]] || return 0
  local vars=()
  mapfile -d '' vars <"$WS_BASE_ENV"
  exec env -i "${vars[@]}" WS_BASE_ENV="$WS_BASE_ENV" WS_BASE_RESTORED=1 SHLVL=$((${SHLVL:-1} - 1)) "$@"
}

ws_base_env_save() {  # saves this environment once (call it with the workspace variables cleared); sets WS_BASE_ENV
  unset WS_BASE_RESTORED
  if [[ -n ${WS_BASE_ENV:-} && -f $WS_BASE_ENV ]]; then export WS_BASE_ENV; return 0; fi
  WS_BASE_ENV=$(mktemp "${XDG_RUNTIME_DIR:-${TMPDIR:-/tmp}}/ws-base-env.XXXXXX")
  env -0 | grep -zvE "$_WS_BASE_SKIP" >"$WS_BASE_ENV" || true
  export WS_BASE_ENV
}

ws_wcd_function() {  # ws_wcd_function <ws command>: prints the definition of wcd, calling that ws
  local ws=$1
  cat <<EOF
# wcd [<workspace>] [<folder>]: cd to a workspace's root, or a folder in it; without a workspace, the active one.
wcd() {
  local root=
  if [ \$# -ge 2 ] || { [ \$# -eq 1 ] && root=\$($ws -C "\$1" config workspace.root 2>/dev/null); }; then
    [ -n "\$root" ] || root=\$($ws -C "\$1" config workspace.root) || return
    shift
  elif [ -n "\${WS_ACTIVE-}" ]; then
    root=\$WS_ACTIVE
  else
    echo "wcd: no active workspace; name one (see: ws ls)" >&2; return 2
  fi
  cd "\$root\${1:+/\$1}"
}
EOF
}
