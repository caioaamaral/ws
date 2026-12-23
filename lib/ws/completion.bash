# Bash completion for the ws CLI and wcd. bash-completion loads it lazily, the first time one of
# them is completed: `ws bootstrap` links it as ~/.local/share/bash-completion/completions/{ws,wcd}.
# Only the commands that can run are offered: outside a workspace the "anywhere" ones, in one (WS_ACTIVE,
# CLAUDE_PROJECT_DIR, or -C <workspace> on the line) all of them, with that workspace's data.
[ -n "${BASH_VERSION:-}" ] || return 0

_WS_LIB=$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")
_WS_TOOL=$(dirname "$(dirname "$_WS_LIB")")
_WS_HOME=${WS_HOME:-$HOME/ws}

# _ws_root [<workspace>]: the root of that workspace, else the active one; fails outside one.
_ws_root() {
  if [[ -n ${1:-} ]]; then "$_WS_TOOL/bin/ws" -C "$1" config workspace.root 2>/dev/null
  else env -u WS_TARGET "$_WS_TOOL/bin/ws" config workspace.root 2>/dev/null; fi
}

_ws_commands() {  # _ws_commands <in a workspace: 0|1>
  local command list=(ls activate exec workspace bootstrap document ide config help)
  (($1)) && list+=(deactivate claude task manifest package status housekeeping ci)
  for command in "${list[@]}"; do
    [[ $command == help || -x $_WS_LIB/ws-$command || -f $_WS_LIB/commands/$command.py || -f $_WS_LIB/$command/cli.py ]] &&
      echo "$command"
  done
}

_ws_workspaces() {
  ( . "$_WS_LIB/common.sh" && ws_list | while IFS= read -r root; do ws_conf "$root" workspace.name; done )
}

_ws_jobs() {
  local job
  for job in "$_WS_TOOL"/ci/jobs/*.sh; do
    [[ -f $job ]] && { job=${job##*/}; echo "${job%.sh}"; }
  done
}

_ws_sessions() {  # _ws_sessions <root> entrypoints|all
  local registry="$1/.claude/sessions.json"
  [[ -f $registry ]] || return
  python3 - "$registry" "$2" <<'PY'
import json, sys
registry = json.load(open(sys.argv[1]))
names = list(registry.get('entrypoints', {}))
if sys.argv[2] != 'entrypoints':
    names += [fork['name'] for fork in registry.get('forks', {}).values() if fork.get('name')]
print('\n'.join(names))
PY
}

_ws_folders() {  # _ws_folders <root> <current>: folders under root, with a trailing /
  [[ -d $1 ]] || return
  COMPREPLY=($(cd "$1" && compgen -d -S / -- "$2"))
  compopt -o nospace 2>/dev/null
}

_ws_words() {  # cur, words, cword; session names hold a colon (ws:topic): with bash-completion, keep it in the word
  if declare -F _get_comp_words_by_ref >/dev/null; then
    _get_comp_words_by_ref -n : cur words cword
  else
    cur=${COMP_WORDS[COMP_CWORD]} words=("${COMP_WORDS[@]}") cword=$COMP_CWORD
  fi
}

_ws() {
  local cur words cword
  _ws_words
  local IFS=$'\n'
  local first=1 target=
  if [[ ${words[1]:-} == -C ]]; then
    if ((cword == 2)); then
      COMPREPLY=($(compgen -W "$(_ws_workspaces)" -- "$cur"))
      return 0
    fi
    target=${words[2]:-} first=3
  fi
  _ws_complete "$cur" "$cword" "$first" "$target" "${words[@]}"
  declare -F __ltrim_colon_completions >/dev/null && __ltrim_colon_completions "$cur"
  return 0
}

# Word lists are newline-separated: IFS is a newline, so "a b" would be one word.
_ws_complete() {
  local current=$1 cword=$2 first=$3 target=$4
  shift 4
  local words=("$@")
  local position=$((cword - first)) verb=${words[first]:-}
  local command=${words[first + 1]:-} action=${words[first + 2]:-} previous=${words[cword - 1]:-}
  local root= inside=0
  root=$(_ws_root "$target") && inside=1
  if ((position == 0)); then
    local options=
    ((first == 1)) && options=$'\n-C'
    COMPREPLY=($(compgen -W "$(_ws_commands $inside)$options" -- "$current"))
    return
  fi
  case $verb in
    bootstrap)
      if ((position == 2)); then COMPREPLY=($(compgen -d -- "$current")); fi
      ;;
    status)
      ((inside)) && COMPREPLY=($(compgen -W $'--short\n--help' -- "$current"))
      ;;
    activate)
      if [[ $current == -* ]]; then COMPREPLY=($(compgen -W $'--root\n--dry-run\n--print-wcd\n--help' -- "$current"))
      else COMPREPLY=($(compgen -W "$(_ws_workspaces)" -- "$current")); fi
      ;;
    ide)
      ((position == 1)) && COMPREPLY=($(compgen -W "$(_ws_workspaces)" -- "$current"))
      ;;
    exec)
      if ((position == 1)); then COMPREPLY=($(compgen -W "$(_ws_workspaces)" -- "$current"))
      elif ((position == 2)); then COMPREPLY=($(compgen -c -- "$current"))
      else COMPREPLY=($(compgen -f -- "$current")); fi
      ;;
    config)
      if [[ $current == -* ]]; then
        COMPREPLY=($(compgen -W $'--global\n--local\n--list\n--get\n--get-all\n--get-regexp\n--add\n--unset\n--unset-all\n--edit\n--show-origin\n--name-only' -- "$current"))
      else
        local ws=("$_WS_TOOL/bin/ws") word
        [[ -n $target ]] && ws+=(-C "$target")
        ws+=(config)
        for word in "${words[@]:first+1}"; do [[ $word == --global ]] && ws+=(--global); done
        COMPREPLY=($(compgen -W "$("${ws[@]}" --list --name-only 2>/dev/null | sort -u)" -- "$current"))
      fi
      ;;
    manifest)
      ((inside)) || return
      if ((position == 1)); then
        COMPREPLY=($(compgen -W $'list\navailable\nadd\nremove\nedit\nsync' -- "$current"))
      else
        local ws=("$_WS_TOOL/bin/ws" -C "$root" manifest)
        case $command in
          add) COMPREPLY=($(compgen -W "$("${ws[@]}" available 2>/dev/null | awk '$1 != "*" { print $1 }')" -- "$current")) ;;
          remove) COMPREPLY=($(compgen -W "$("${ws[@]}" list 2>/dev/null | awk '/^  / { print $1 }')" -- "$current")) ;;
          sync) ((position == 2)) && COMPREPLY=($(compgen -W '--check' -- "$current")) ;;
        esac
      fi
      ;;
    document)
      if ((position == 1)); then COMPREPLY=($(compgen -W $'write\nmv\n--help' -- "$current"))
      elif [[ $command == write && $current == -* ]]; then
        COMPREPLY=($(compgen -W $'--kind\n--package\n--branch\n--title\n--dry-run' -- "$current"))
      elif [[ $command == write ]]; then
        ((position == 2)) && COMPREPLY=($(compgen -W "$(WS_HOME=$_WS_HOME; . "$_WS_LIB/common.sh" && ws_roles "$(_ws_root "$target")")" -- "$current"))
      elif [[ $current == -* ]]; then COMPREPLY=($(compgen -W '--dry-run' -- "$current"))
      else COMPREPLY=($(compgen -f -- "$current")); fi
      ;;
    housekeeping)
      ((inside)) && COMPREPLY=($(compgen -W $'--check\n--help' -- "$current"))
      ;;
    ci)
      if [[ $current == -* ]]; then
        COMPREPLY=($(compgen -W $'--all\n--list\n--live\n--tooling\n--help' -- "$current"))
      else
        COMPREPLY=($(compgen -W "$(_ws_jobs)" -- "$current"))
      fi
      ;;
    workspace)
      if ((position == 1)); then COMPREPLY=($(compgen -W $'new\n--help' -- "$current")); return; fi
      case $previous in
        --kind) COMPREPLY=($(compgen -W $'autoproj\nunreal-dev\npackages\ninstance' -- "$current")) ;;
        --path|--source-path) COMPREPLY=($(compgen -d -- "$current")) ;;
        --group) COMPREPLY=($(cd "$_WS_HOME" 2>/dev/null && compgen -d -- "$current")) ;;
        --source|--branch|--url) COMPREPLY=() ;;
        *) [[ $current == -* ]] &&
             COMPREPLY=($(compgen -W $'--kind\n--group\n--path\n--source\n--branch\n--source-path\n--url\n--no-plugins\n--dry-run\n--help' -- "$current")) ;;
      esac
      ;;
    package)
      ((inside)) || return
      if ((position == 1)); then COMPREPLY=($(compgen -W $'new\n--help' -- "$current")); return; fi
      case $previous in
        --kind|--description|-d) COMPREPLY=() ;;
        *) [[ $current == -* ]] && COMPREPLY=($(compgen -W $'--kind\n--description\n--dry-run\n--help' -- "$current")) ;;
      esac
      ;;
    task)
      ((inside)) || return
      if ((position == 1)); then
        COMPREPLY=($(compgen -W $'new\nlist\nshow\nclose\nmigrate\nsubtask\ndecision\ninbox\n--help' -- "$current"))
      elif ((position == 2)); then
        case $command in
          subtask) COMPREPLY=($(compgen -W $'propose\napprove\npark\ndone' -- "$current")) ;;
          decision) COMPREPLY=($(compgen -W 'add' -- "$current")) ;;
          inbox) COMPREPLY=($(compgen -W $'add\nlist\napprove\nchanges\npark' -- "$current")) ;;
          *) [[ $current == -* ]] && COMPREPLY=($(compgen -W $'--json\n--all\n--help' -- "$current")) ;;
        esac
      elif [[ $current == -* ]]; then
        COMPREPLY=($(compgen -W $'--json\n--note\n--title\n--why\n--paths\n--parent\n--type\n--gate\n--blocks\n--refs\n--evidence\n--supersedes\n--veto\n--all' -- "$current"))
      fi
      ;;
    claude)
      ((inside)) || return
      if ((position == 1)); then
        COMPREPLY=($(compgen -W $'list\nentrypoint\nrefresh\nrequest\nhandoff\nfork\nresume\ncontext\nscope\nbrief\npeers\nrename\nrelocate\nrm\nprune' -- "$current"))
      elif [[ $command == relocate ]]; then
        if [[ $current == -* ]]; then
          COMPREPLY=($(compgen -W $'--dry-run\n--rename-sessions' -- "$current"))
        else
          COMPREPLY=($(compgen -d -S / -- "$current"))
          compopt -o nospace 2>/dev/null
        fi
      elif [[ $command == refresh ]]; then
        if [[ $current == -* ]]; then
          COMPREPLY=($(compgen -W $'--request\n--hook' -- "$current"))
        else
          COMPREPLY=($(compgen -W "$(_ws_sessions "$root" entrypoints)" -- "$current"))
        fi
      elif [[ $current == -* && $command == scope ]]; then
        COMPREPLY=($(compgen -W $'--goal\n--paths\n--drop-paths\n--set-paths\n--reset-paths\n--done' -- "$current"))
      elif [[ $command == brief ]]; then
        if ((position == 2)); then
          COMPREPLY=($(compgen -W $'set\nask\ndrop\nshow\nread\nanswer\ndelivered\nseen' -- "$current"))
        elif [[ $current == -* ]]; then
          case $action in
            set) COMPREPLY=($(compgen -W $'--done\n--next\n--session' -- "$current")) ;;
            ask) COMPREPLY=($(compgen -W $'--option\n--recommend\n--link\n--side\n--session' -- "$current")) ;;
            show) COMPREPLY=($(compgen -W $'--json\n--session' -- "$current")) ;;
            *) COMPREPLY=($(compgen -W '--session' -- "$current")) ;;
          esac
        elif [[ $previous == --session ]]; then
          COMPREPLY=($(compgen -W "$(_ws_sessions "$root" all)" -- "$current"))
        fi
      elif [[ $current == -* && $command == list ]]; then
        COMPREPLY=($(compgen -W $'--stale\n--json\n--all' -- "$current"))
      elif [[ $current == -* && $command == fork ]]; then
        COMPREPLY=($(compgen -W $'--name\n--goal\n--paths\n--handoff\n--prompt\n--start\n--print' -- "$current"))
      elif [[ $command == fork && $previous == --handoff ]]; then
        COMPREPLY=($(cd "$root" && compgen -f -- "${current:-.ws/agents/handoffs/}"))
      elif [[ $command == request ]]; then
        if [[ $current == -* ]]; then
          COMPREPLY=($(compgen -W $'--now\n--done\n--decline\n--take\n--back\n--reason\n--by\n--list\n--json\n--hook' -- "$current"))
        elif [[ $previous == --done || $previous == --decline || $previous == --take || $previous == --back ]]; then
          COMPREPLY=($(compgen -W "$(cd "$root/.ws/agents/requests" 2>/dev/null && ls */*.md 2>/dev/null | sed -n 's|^.*/\(.*\)\.md$|\1|p')" -- "$current"))
        elif ((position == 2)); then
          COMPREPLY=($(compgen -W "$(_ws_sessions "$root" all)" -- "$current"))
        fi
      elif [[ $command == handoff ]]; then
        if [[ $current == -* ]]; then
          COMPREPLY=($(compgen -W $'--list\n--json\n--take\n--back\n--decline\n--reason\n--by' -- "$current"))
        elif [[ $previous == --take || $previous == --back || $previous == --decline ]]; then
          COMPREPLY=($(compgen -W "$(ls "$root/.ws/agents/handoffs" "$root/.claude/handoffs" 2>/dev/null | sed -n 's/\.md$//p' | grep -vx README)" -- "$current"))
        fi
      elif [[ $current == -* && $command == prune ]]; then
        COMPREPLY=($(compgen -W $'--days\n--done\n--yes' -- "$current"))
      elif ((position == 2)); then
        case $command in
          fork) COMPREPLY=($(compgen -W "$(_ws_sessions "$root" entrypoints)" -- "$current")) ;;
          resume|context|scope|peers|rm|rename) COMPREPLY=($(compgen -W "$(_ws_sessions "$root" all)" -- "$current")) ;;
          entrypoint|ep) COMPREPLY=($(compgen -W $'add\ntag\nremove' -- "$current")) ;;
        esac
      elif ((position == 3)) && [[ $command == entrypoint || $command == ep ]]; then
        if [[ $action == add ]]; then
          COMPREPLY=($(compgen -W "workspace"$'\n'"$(ls "$root/src" 2>/dev/null)" -- "$current"))
        else
          COMPREPLY=($(compgen -W "$(_ws_sessions "$root" entrypoints)" -- "$current"))
        fi
      fi
      ;;
  esac
}

# wcd [<workspace>] [<folder>]: workspace names (and, in an activated shell, folders of it), then folders of that one.
_wcd() {
  local cur words cword
  _ws_words
  local IFS=$'\n'
  if ((cword == 1)); then
    local names
    names=$(_ws_workspaces)
    if [[ -n ${WS_ACTIVE:-} && -d $WS_ACTIVE ]]; then
      _ws_folders "$WS_ACTIVE" "$cur"
      COMPREPLY+=($(compgen -W "$names" -- "$cur"))
    else
      COMPREPLY=($(compgen -W "$names" -- "$cur"))
    fi
  elif ((cword == 2)); then
    local root
    root=$(_ws_root "${words[1]}") && _ws_folders "$root" "$cur"
  fi
  return 0
}

complete -F _ws ws
complete -F _wcd wcd
