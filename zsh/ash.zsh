# ash phase 1 — structured transcript sink + router confidence logging.
# Source from ~/.zshrc AFTER your normal setup. No agent action, no routing
# around the shell: every accepted line still runs normally.
#
#   source ~/Desktop/code/ash/zsh/ash.zsh
#
# Events go to $ASH_TRANSCRIPT_DIR/$ASH_SESSION.jsonl (default
# ~/.local/state/ash/sessions/ash-<date>-<pid>.jsonl), redacted by ash_sink.py.

ASH_ROOT="${ASH_ROOT:-$HOME/Desktop/code/ash}"
ASH_SESSION="${ASH_SESSION:-ash-$(date +%Y%m%d)-$$}"
ASH_SINK="$ASH_ROOT/src/ash_sink.py"
ASH_CLIENT="$ASH_ROOT/src/ash_router_client.py"
ASH_STARTED_MS=""
ASH_LAST_CMD=""
ASH_PENDING_TEXT=""
ASH_PENDING_DECISION=""

autoload -Uz add-zsh-hook

_ash_sink() {
  python3 "$ASH_SINK" --session "$ASH_SESSION" "$@" 2>/dev/null
}

ash-accept-line() {
  local line="$BUFFER"
  if [[ -n "$line" ]]; then
    ASH_PENDING_TEXT="$line"
    ASH_PENDING_DECISION="$(python3 "$ASH_CLIENT" "$line" 2>/dev/null)"
  fi
  zle accept-line
}

_ash_preexec() {
  local cmd="$1"
  if [[ -n "$ASH_PENDING_TEXT" ]]; then
    cmd="$ASH_PENDING_TEXT"
  fi
  ASH_LAST_CMD="$cmd"
  ASH_STARTED_MS="$(date +%s%3N)"
  _ash_sink --kind command_start --text "$cmd" --decision "$ASH_PENDING_DECISION"
  ASH_PENDING_TEXT=""
  ASH_PENDING_DECISION=""
}

_ash_precmd() {
  local rc=$?
  if [[ -n "$ASH_STARTED_MS" ]]; then
    _ash_sink --kind command_end --text "$ASH_LAST_CMD" --exit "$rc" --started "$ASH_STARTED_MS"
    ASH_STARTED_MS=""
    ASH_LAST_CMD=""
  fi
}

if [[ -o interactive ]]; then
  zle -N ash-accept-line
  bindkey '^M' ash-accept-line
  bindkey '^J' ash-accept-line
fi
add-zsh-hook preexec _ash_preexec
add-zsh-hook precmd _ash_precmd
