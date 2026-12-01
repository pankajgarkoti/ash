# POSIX sh fragment shared by ash-ask, ash-run and the non-interactive env
# files. It deliberately does not enable anything on its own: an installed
# ~/.config/ash/env file is the opt-in, and inline environment wins over it.
ASH_CONFIG="${ASH_CONFIG:-$HOME/.config/ash/env}"
if [ -f "$ASH_CONFIG" ]; then
  # shellcheck disable=SC1090
  . "$ASH_CONFIG"
fi
ASH_ROOT="${ASH_ROOT:-$HOME/Desktop/code/ash}"
ASH_SESSION="${ASH_SESSION:-ash-ni-$(date +%Y%m%d)}"
ASH_LEVEL="${ASH_LEVEL:-L1}"
ASH_AGENT_ENABLED="${ASH_AGENT_ENABLED:-0}"

# Plain SSH with bash never sources .zshrc, so the provider binary and the
# installed shims must be on PATH here. Existing PATH entries still win.
PATH="$HOME/.opencode/bin:$HOME/.local/bin:$PATH"
export ASH_ROOT ASH_SESSION ASH_LEVEL ASH_AGENT_ENABLED ASH_CONFIG PATH
