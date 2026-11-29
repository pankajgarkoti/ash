# ash additions for ~/.zshrc — phase 1 is observability only (no agent action).
#
# Config is .zshrc with a few custom additions (no separate DSL).
# The real ash_* builtins arrive with the shell patch set (phase 2+).

# --- READ BY PHASE 1 -------------------------------------------------------
export ASH_ROOT="$HOME/Desktop/code/ash"
export ASH_TRANSCRIPT_DIR="$HOME/.local/state/ash/sessions"
# Optional: override the session name (default is ash-<date>-<pid>).
# export ASH_SESSION="ash-$(date +%Y%m%d)-$$"
# Optional: override the router socket path (default $XDG_RUNTIME_DIR/ash-router-<uid>.sock).
# export ASH_ROUTER_SOCKET="/run/user/$(id -u)/ash-router.sock"
source "$ASH_ROOT/zsh/ash.zsh"

# --- PHASE 2 / CONFIG-RESERVED: NOT READ BY PHASE 1 -------------------------
# Everything below documents the intended surface only. Setting it today has
# no effect: phase 1 never intervenes, never calls an agent, and has no output
# capture or transcript window. Do not rely on these until the patch set ships.

# Router intervention level: L0 | L1 (default) | L2 | L3. See LABELING.md.
# RESERVED (phase 2). Phase 1 only logs the route; it never changes execution.
# export ASH_LEVEL=L1

# Explicit per-line overrides are planned for every level:
#   '? <text>' forces agent,  '! <cmd>' forces shell.
# RESERVED (phase 2): these are currently plain shell text, not interpreted.

# Inference provider for the (future) agent path; the router itself is local.
# RESERVED (phase 2).
# export ASH_AGENT_PROVIDER=hy4-flash-free

# Transcript window cap. RESERVED (phase 2); phase 1 appends unbounded JSONL.
# export ASH_TRANSCRIPT_MAX_KB=8

# Offline mode (refuse remote calls). RESERVED (phase 2); no remote calls exist.
# export ASH_OFFLINE=1

# Secret redaction is implemented in src/redact.py (source of truth), not here.
# The list below mirrors its current _PATTERNS for documentation only; editing
# this variable does not change redaction. Phase-1 patterns, in order:
ash_redact_patterns=(
  'AKIA[0-9A-Z]{16}'
  '(?i)\b(ghp|gho|github_pat)_[A-Za-z0-9_]+'
  '(?i)\b(xox[baprs]-[A-Za-z0-9-]+)'
  '(?i)\bbearer\s+[A-Za-z0-9\-._~+/=]{8,}'
  '(?i)\b(api[_-]?key|apikey|secret|passwd|password|token)\b[ \t]*[:=]?[ \t]*['\''"]?\S+'
  '-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----'
  '\b[A-Za-z0-9_\-+/=]{24,}\b'
)
