#!/usr/bin/env bash
# The roles and the templates: `ws bootstrap` installs the built-ins into the data folder (once, then "ok"), never reads
# them from the package; the lookup of common.sh (ws_roles, ws_role_get, ws_template_dirs, ws_template,
# ws_containing, ws_scope_root) follows lookup.scope, lookup.order, a role's final and workspace.isolated; `ws workspace new`
# takes the instance's workspace/ over the built-in. Then the instance's roles (check_roles, tried first on a sandbox
# instance, then run on the real one when it has a .ws/config): each has a path and a kind, a shape (file or folder),
# a boolean track and final, and a folder role a template, unless its made-by names the command that makes its documents.
set -uo pipefail
ws=$WS_TOOL/bin/ws
status=0
fail() { echo "   FAIL: $*"; status=1; }
real_home=$WS_HOME
sandbox=$(mktemp -d)
trap 'rm -rf "$sandbox"' EXIT
unset WS_TARGET WS_ACTIVE CLAUDE_PROJECT_DIR

# --- ws bootstrap installs the built-ins, in a sandbox HOME ---------------------------------------------------------------
h=$sandbox/h
mkdir -p "$h"
setup() { env -u XDG_DATA_HOME -u XDG_BIN_HOME -u XDG_STATE_HOME -u WS_DATA -u BASH_COMPLETION_USER_DIR \
  HOME="$h" WS_HOME="$sandbox/home" "$ws" bootstrap 2>&1; }
data=$h/.local/share/ws/templates
out=$(setup) || fail "ws bootstrap: $out"
grep -q '^  install .*templates (.*workspace' <<<"$out" || fail "ws bootstrap does not say it installed the templates ($out)"
diff -rq "$WS_TOOL/templates" "$data" >/dev/null 2>&1 || fail 'the installed templates differ from the package'
out=$(setup)
grep -qE '^  ok +~/.local/share/ws/templates' <<<"$out" || fail "a second ws bootstrap is not ok ($out)"
echo stale >"$data/workspace/stale"
setup >/dev/null
[[ -e $data/workspace/stale ]] && fail 'ws bootstrap leaves files an older install put there'
mkdir -p "$sandbox/home"
ln -s "$WS_TOOL/templates" "$sandbox/home/templates"
grep -q 'note .*templates links into the package' <<<"$(setup)" || fail 'no note for ~/ws/templates linking into the package'
rm "$sandbox/home/templates"

# --- the lookup -----------------------------------------------------------------------------------------------------
export WS_HOME=$sandbox/home WS_DATA=$h/.local/share/ws
w=$WS_HOME/g/w
mkdir -p "$WS_HOME/.ws" "$w/.ws" "$w/plans/x" "$WS_HOME/templates/plan" "$w/templates/plan" "$WS_HOME/templates/report" \
  "$w/templates/report" "$WS_DATA/templates/issue"
ic() { git config -f "$WS_HOME/.ws/config" "$@"; }
wsc() { git config -f "$w/.ws/config" "$@"; }
ic workspace.name hub; ic workspace.kind instance
ic role.plan.path 'plans/<package>/<name>/'; ic role.plan.kind plan; ic role.plan.shape folder; ic role.plan.track true
ic role.report.path 'repports/<package>/<name>/'; ic role.report.kind report; ic role.report.final true
wsc workspace.name w; wsc workspace.kind packages
wsc role.plan.kind wplan; wsc role.report.kind wreport; wsc role.report.track false; wsc role.note.path 'notes/<name>.md'
lookup() { bash -c '. "$WS_TOOL/lib/ws/common.sh"; "$@"' lookup "$@"; }

# check_roles <label>: the roles of the instance $WS_HOME, as the real instance's are checked; prints its failures
check_roles() {
  local label=$1 config=$WS_HOME/.ws/config role key
  for role in $(lookup ws_roles); do
    get() { git config -f "$config" "role.$role.$1"; }
    [[ -n $(get path) && -n $(get kind) ]] || echo "$label role $role: no path or no kind"
    case $(get shape) in file|folder) ;; *) echo "$label role $role: shape must be file or folder" ;; esac
    for key in track final; do
      case $(get $key) in ''|true|false) ;; *) echo "$label role $role: $key must be true or false" ;; esac
    done
    if git config -f "$config" "role.$role.made-by" >/dev/null; then
      [[ -n $(get made-by | tr -d '[:space:]') ]] || echo "$label role $role: made-by names no command"
    elif [[ $(get shape) == folder ]] && ! lookup ws_template "$role" >/dev/null; then
      echo "$label role $role: no template"
    fi
  done
}

[[ $(lookup ws_roles "$w" | sort | paste -sd,) == note,plan,report ]] || fail "ws_roles: $(lookup ws_roles "$w" | paste -sd,)"
[[ $(lookup ws_roles | sort | paste -sd,) == plan,report ]] || fail 'ws_roles without a workspace: the instance only'
[[ $(lookup ws_lookup scope) == document && $(lookup ws_lookup order) == inner-first ]] || fail 'lookup defaults'
[[ $(lookup ws_containing "$w/plans/x/y") == "$w" ]] || fail 'ws_containing: the workspace holding a folder'
lookup ws_containing "$WS_HOME/plans" >/dev/null && fail 'ws_containing: the instance is no workspace of its own'
[[ $(lookup ws_scope_root "$w/plans/x") == "$w" ]] || fail 'ws_scope_root: scope document'

# inner-first: the workspace's key and template win; a final role keeps the instance's
[[ $(lookup ws_role_get plan kind "$w") == wplan ]] || fail 'inner-first: the workspace replaces a key'
[[ $(lookup ws_role_get plan track "$w") == true ]] || fail 'a key the workspace leaves unset comes from the instance'
[[ $(lookup ws_role_get report kind "$w") == report ]] || fail 'final: the workspace does not replace a key'
[[ $(lookup ws_role_get report track "$w") == false ]] || fail 'final: the workspace extends with a key the instance leaves unset'
[[ $(lookup ws_template plan "$w") == "$w/templates/plan" ]] || fail 'inner-first: the workspace template wins'
[[ $(lookup ws_template report "$w") == "$WS_HOME/templates/report" ]] || fail 'final: the instance template wins'
[[ $(lookup ws_template_dirs report "$w" | paste -sd' ') == "$WS_HOME/templates/report $WS_DATA/templates/report" ]] ||
  fail 'final: the workspace folder is not looked at'
[[ $(lookup ws_template issue "$w") == "$WS_DATA/templates/issue" ]] || fail 'the built-in when nothing replaces it'
lookup ws_template nothing "$w" >/dev/null && fail 'ws_template: a role with no template fails'

# instance-first
ic lookup.order instance-first
[[ $(lookup ws_role_get plan kind "$w") == plan ]] || fail 'instance-first: the instance key wins'
[[ $(lookup ws_template_dirs plan "$w" | paste -sd' ') == "$WS_HOME/templates/plan $w/templates/plan $WS_DATA/templates/plan" ]] ||
  fail 'instance-first: the order of the folders'
# scope session
ic lookup.scope session
[[ $(CLAUDE_PROJECT_DIR=$w lookup ws_scope_root "$WS_HOME/plans") == "$w" ]] || fail 'ws_scope_root: scope session'
# isolated: nothing of the instance
wsc workspace.isolated true
[[ $(lookup ws_lookup order "$w") == inner-first ]] || fail 'isolated: the instance policy applies'
[[ $(lookup ws_roles "$w" | sort | paste -sd,) == note,plan,report ]] || fail 'isolated: its own roles'
[[ -z $(lookup ws_role_get plan path "$w") ]] || fail 'isolated: an instance key read'
[[ $(lookup ws_template_dirs report "$w" | paste -sd' ') == "$w/templates/report $WS_DATA/templates/report" ]] ||
  fail 'isolated: the instance templates looked at'

# --- check_roles, on a sandbox instance: made-by stands for the template -----------------------------------------
(
  export WS_HOME=$sandbox/roles WS_DATA=$sandbox/roles-data
  mkdir -p "$WS_HOME/.ws" "$WS_HOME/templates/plan"
  rc() { git config -f "$WS_HOME/.ws/config" "$@"; }
  rc role.plan.path 'plans/<name>/'; rc role.plan.kind plan; rc role.plan.shape folder
  rc role.task.path 'tasks/<package>/<name>/'; rc role.task.kind task; rc role.task.shape folder
  rc role.task.made-by 'ws task new'
  [[ $(lookup ws_role_get task made-by) == 'ws task new' ]] || echo 'ws_role_get: made-by not read'
  out=$(check_roles sandbox); [[ -z $out ]] || echo "made-by: a folder role with no template refused ($out)"
  rc role.note.path 'notes/<name>/'; rc role.note.kind note; rc role.note.shape folder
  [[ $(check_roles sandbox) == 'sandbox role note: no template' ]] || echo 'a folder role with no template and no made-by passes'
  rc --unset-all role.note.path; rc --unset-all role.note.kind; rc --unset-all role.note.shape
  rc role.task.made-by ' '
  [[ $(check_roles sandbox) == 'sandbox role task: made-by names no command' ]] || echo 'an empty made-by passes'
) | while read -r line; do echo "   FAIL: $line"; done | grep . && status=1

# --- ws workspace new takes the instance's workspace/ over the built-in ----------------------------------------------------
out=$("$ws" workspace new n1 --kind packages --path "$sandbox/n1" --no-plugins 2>&1) || fail "ws workspace new (built-in): $out"
[[ -f $sandbox/n1/CLAUDE.md ]] || fail 'ws workspace new: the built-in template'
mkdir -p "$WS_HOME/templates/workspace/.ws"
echo '# {{name}} of the instance' >"$WS_HOME/templates/workspace/README.md"
printf '[workspace]\n\tname = {{name}}\n' >"$WS_HOME/templates/workspace/.ws/config.template"
out=$("$ws" workspace new n2 --kind packages --path "$sandbox/n2" --no-plugins 2>&1) || fail "ws workspace new (instance): $out"
[[ $(cat "$sandbox/n2/README.md" 2>/dev/null) == '# n2 of the instance' && ! -e $sandbox/n2/CLAUDE.md ]] ||
  fail "ws workspace new: the instance's template does not win"
rm -rf "$WS_HOME/templates/workspace" "$WS_DATA/templates/workspace"
out=$("$ws" workspace new n3 --kind packages --path "$sandbox/n3" --no-plugins 2>&1) && fail 'ws workspace new without a template'
grep -q 'run: ws bootstrap' <<<"$out" || fail "ws workspace new without a template does not say to run ws bootstrap ($out)"

# --- the real instance's roles ----------------------------------------------------------------------------------
config=$real_home/.ws/config
if [[ -f $config ]]; then
  export WS_HOME=$real_home
  unset WS_DATA
  roles=$(lookup ws_roles)
  out=$(check_roles instance)
  [[ -z $out ]] || { echo "$out" | sed 's/^/   FAIL: /'; status=1; }
  for key in scope order; do
    value=$(git config -f "$config" "lookup.$key")
    case $key:${value:-unset} in scope:document|scope:session|order:inner-first|order:instance-first|*:unset) ;;
      *) fail "instance lookup.$key: unknown value $value" ;; esac
  done
  ((status)) || echo "   the instance's roles: $(echo $roles | sed 's/ /, /g')"
fi
((status)) || echo '   ws bootstrap installs the built-ins; the lookup: scope, order, final, isolated; ws workspace new takes the instance template'
exit $status
