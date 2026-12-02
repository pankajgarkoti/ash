# LEGACY: phase-1 stock zsh hooks (preexec/precmd) from before ash became a
# first-class zsh fork. New users should use the fork's native integration
# instead: source "$ASH_ZSH_ROOT/ash/ash.zsh" (see README.md). This file is
# kept only for the lightweight, opt-in, observability-only path.
#
# ash phase 1: structured transcript sink + router confidence logging.
# Source from ~/.zshrc AFTER your normal setup. No agent action, no routing
# around the shell: every accepted line still runs normally.
# Stock zsh hooks only (preexec/precmd): no ZLE widget, no keybinding overrides.
#
#   source ~/Desktop/code/ash/zsh/ash.zsh
#
# Events go to $ASH_TRANSCRIPT_DIR/$ASH_SESSION.jsonl (default
# ~/.local/state/ash/sessions/ash-<date>-<pid>.jsonl), redacted by ash_sink.py.
# The router daemon is warmed in the background at source time. If it is not
# ready when a command is accepted, the decision is skipped rather than waited
# on, so the prompt stays fast.

# Source guard: .zshenv and .zshrc can both reach this file.
if [[ -n "${ASH_ZSH_LOADED:-}" ]]; then
  return 0
fi
ASH_ZSH_LOADED=1

ASH_ROOT="${ASH_ROOT:-$HOME/Desktop/code/ash}"
ASH_SESSION="${ASH_SESSION:-ash-$(date +%Y%m%d)-$$}"
ASH_SINK="$ASH_ROOT/src/ash_sink.py"
ASH_CLIENT="$ASH_ROOT/src/ash_router_client.py"
ASH_STARTED_MS=""
ASH_LAST_CMD=""
ASH_PENDING_DECISION=""
ASH_LEVEL="${ASH_LEVEL:-L1}"

autoload -Uz add-zsh-hook

_ash_sink() {
  python3 "$ASH_SINK" --session "$ASH_SESSION" "$@" 2>/dev/null
}

_ash_preexec() {
  local cmd="$1"
  local decision=""
  if [[ -n "$cmd" ]]; then
    decision="$(python3 "$ASH_CLIENT" --no-start "$cmd" 2>/dev/null)"
  fi
  ASH_LAST_CMD="$cmd"
  ASH_PENDING_DECISION="$decision"
  ASH_STARTED_MS="$(date +%s%3N)"
  _ash_sink --kind command_start --text "$cmd" --decision "$decision"
}

_ash_precmd() {
  local rc=$?
  if [[ -n "$ASH_STARTED_MS" ]]; then
    _ash_sink --kind command_end --text "$ASH_LAST_CMD" --exit "$rc" --started "$ASH_STARTED_MS"
    ASH_STARTED_MS=""
    ASH_LAST_CMD=""
  fi
}

# Non-blocking warm-up: --no-start above fails fast if the socket is not ready.
if [[ -o interactive ]]; then
  python3 "$ASH_CLIENT" --warm >/dev/null 2>&1 &
fi

add-zsh-hook preexec _ash_preexec
add-zsh-hook precmd _ash_precmd

# Non-interactive zsh -c has no preexec/precmd. TRAPDEBUG is a stock zsh hook
# that also fires without a PTY, so plain `ssh host 'zsh -c "..."'` still has a
# command log for a later ash-ask. It is installed only for non-interactive
# shells: the interactive preexec/precmd sink above stays untouched.
if [[ ! -o interactive ]]; then
  _ash_ni_debug() {
    local cmd="${ZSH_DEBUG_CMD:-}"
    case "$cmd" in
      ash-run*|ash-ask*|_ash_ni*|*ash_sink.py*|*ash_ni.py*) return 0 ;;
      *ash.zsh*|*ASH_ZSH_LOADED*|*ASH_AGENT_ENABLED*|*ash_shell.py*) return 0 ;;
      return|return\ 0) return 0 ;;
    esac
    [[ -z "$cmd" ]] && return 0
    python3 "$ASH_ROOT/src/ash_ni.py" log --session "$ASH_SESSION" \
      --text "$cmd" 2>/dev/null
  }
  TRAPDEBUG() { _ash_ni_debug "$@"; }
fi

# Explicit opt-in agent path. No keybinding changes, no ZLE widget, no silent
# rerouting. The command still runs normally; use `ash-ask <text>` for NL work.
# Since agent v0.2 an admitted proposal runs in the agent turn at L1+ with no
# confirmation. `ash-confirm <id>` remains only an optional manual replay tool
# for pending records that never auto-executed; it refuses ids that already ran.
if [[ "${ASH_AGENT_ENABLED:-0}" == "1" ]]; then
  ash-ask() {
    python3 "$ASH_ROOT/src/ash_shell.py" --line "$*" --session "$ASH_SESSION" \
      --decision "$ASH_PENDING_DECISION" --level "$ASH_LEVEL"
  }
  ash-confirm() {
    python3 "$ASH_ROOT/src/ash_confirm.py" "$@"
  }
fi
