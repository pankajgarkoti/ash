# ash fork — ZLE integration.
#
# Source this from ~/.zshrc AFTER the fork is installed.  It defines the
# explicit `ash-ask` widget and binds it to Ctrl-X a.  Nothing here reroutes
# typed commands: the widget only runs when that key sequence is pressed.
#
#   source /path/to/ash-zsh/ash/ash.zsh
#
# Optional settings (export before sourcing):
#   ASH_ROOT=/path/to/ash        ash agent loop / sink Python code
#   ASH_LEVEL=L1                 intervention level for proposals
#   ASH_ASK_TIMEOUT=45           bounded wait, seconds (1..600)
#   ASH_ASK_KEY='^Xa'            key sequence for the widget
#
# The opt-in gate from ash still applies: ASH_AGENT_ENABLED must be 1/true/yes.

if [[ -n "${ASH_ZLE_LOADED:-}" ]]; then
  return 0
fi
ASH_ZLE_LOADED=1

: "${ASH_ROOT:=$HOME/Desktop/code/ash}"
: "${ASH_LEVEL:=L1}"
: "${ASH_ASK_TIMEOUT:=45}"
: "${ASH_ASK_KEY:='^Xa'}"

# Explicit, opt-in agent turn.  With no query argument and a live ZLE, prompt
# in the minibuffer with vared.  Non-interactive callers pass the query as $1
# (used by the smoke tests); no minibuffer is attempted there.
ash-ask-widget() {
  emulate -L zsh
  local query="${1-}" reply rc

  if [[ -z "$query" ]]; then
    if [[ -o zle ]]; then
      query=''
      vared -p 'ash> ' query || return 1
    else
      print -ru2 -- 'ash-ask: no query (non-interactive callers pass one)'
      return 1
    fi
  fi
  [[ -z "$query" ]] && return 1

  ash-ask "$query"
  rc=$?
  (( rc == 0 )) || return "$rc"

  reply="${ASH_REPLY-}"
  if [[ -o zle ]]; then
    # Shown in the minibuffer, never inserted into the command line.  The
    # reply is also kept in a parameter for status lines / later inspection.
    ASH_LAST_REPLY="$reply"
    if [[ -n "$reply" ]]; then
      zle -M "ash: $reply"
    else
      zle -M 'ash: no reply'
    fi
  else
    print -r -- "$reply"
  fi
  return 0
}

if [[ -o zle ]]; then
  zle -N ash-ask-widget
  bindkey "$ASH_ASK_KEY" ash-ask-widget
fi
