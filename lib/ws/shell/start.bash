rm -f -- @rcfile@
[ -f ~/.bashrc ] && . ~/.bashrc
unset WS_ROOT WS_ACTIVE WS_NAME WS_TARGET WS_SHELL_ROOT AUTOPROJ_CURRENT_ROOT
if [ -f @env_sh@ ]; then
  . @env_sh@ >/dev/null || echo @env_sh_failed@ >&2
fi
WS_ACTIVE=@root@ WS_ROOT=@root@ WS_NAME=@name@
export WS_ACTIVE WS_ROOT WS_NAME
# deactivate: leave this shell (the workspace's environment goes with it).
deactivate() { exit "${1:-0}"; }
# ws: activate replaces this shell (no nesting), deactivate leaves it; anything else is the ws command.
ws() {
  case "${1-}" in
    activate)
      case " $* " in *" -h "*|*" --help "*) @ws@ "$@"; return ;; esac
      @ws@ activate --dry-run "${@:2}" >/dev/null || return
      exec @ws@ "$@" ;;
    deactivate) exit 0 ;;
    *) @ws@ "$@" ;;
  esac
}
@wcd@
case "${PS1-}" in *__ws_ps1*|*WS_NAME*) ;; *) PS1='(${WS_NAME}) '"${PS1-}" ;; esac
@cd@
true
