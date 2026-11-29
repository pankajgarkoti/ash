# ash additions for ~/.zshrc — phase 1 is observability only (no agent action).
#
# Config is .zshrc with a few custom additions (no separate DSL).
# The real ash_* builtins arrive with the shell patch set (phase 2+).
export ASH_ROOT="$HOME/Desktop/code/ash"
source "$ASH_ROOT/zsh/ash.zsh"
# This file documents the intended surface so router/config stay consistent.

# Router intervention level: L0 | L1 (default) | L2 | L3. See LABELING.md.
ASH_LEVEL=L1

# Explicit per-line overrides work at every level:
#   '? <text>' forces agent,  '! <cmd>' forces shell.

# Inference provider for the agent path (router itself is always local).
ASH_AGENT_PROVIDER=hy4-flash-free

# Transcript: turn-by-turn; tool calls redacted at turn end.
# Output is either a command's output or the agent's reply — no tool-call log.
ASH_TRANSCRIPT_DIR="$HOME/.local/state/ash/sessions"
ASH_TRANSCRIPT_MAX_KB=8

# Offline mode: refuse remote calls, fall back to shell-only.
# export ASH_OFFLINE=1

# Secret patterns redacted before anything reaches the agent or data/.
ash_redact_patterns=(
  'AKIA[0-9A-Z]{16}'
  '(ghp|gho|github_pat)_[A-Za-z0-9_]+'
)
