# ash phase 1 — structured transcript sink + router confidence logging.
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

# Explicit opt-in agent path. No keybinding changes, no ZLE widget, no silent
# rerouting. The command still runs normally; use `ash-ask <text>` for NL work.
# A proposal is only ever run by `ash-confirm <id>`, which looks the exact
# command up in the session's pending store and re-checks policy before running.
if [[ "${ASH_AGENT_ENABLED:-0}" == "1" ]]; then
  ash-ask() {
    python3 "$ASH_ROOT/src/ash_shell.py" --line "$*" --session "$ASH_SESSION" \
      --decision "$ASH_PENDING_DECISION" --level "$ASH_LEVEL"
  }
  ash-confirm() {
    python3 "$ASH_ROOT/src/ash_confirm.py" "$@"
  }
fi
