# ash additions for ~/.zshrc: phase 1 is observability only (no agent action).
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
# LEGACY phase-1 stock hooks. The zsh fork's native integration is
# "$ASH_ROOT/ash/ash.zsh" (see README.md). Keep this line only for the
# lightweight observability-only path.
source "$ASH_ROOT/zsh/ash.zsh"

# --- NON-INTERACTIVE / PLAIN SSH -------------------------------------------
# One-shot install links ash-ask and ash-run into ~/.local/bin, writes
# ~/.config/ash/env and wires BASH_ENV for non-interactive bash:
#   "$ASH_ROOT/bin/ash-install.sh"
# sshd must allow PermitUserEnvironment for ~/.ssh/environment to be read.
# The opt-in gate is still required; without it the shim exits 2.
# export ASH_AGENT_ENABLED=1
# export ASH_LEVEL=L1
# export ASH_SESSION="ash-ni-$(date +%Y%m%d)"
# Plain SSH, no PTY, no zsh function needed:
#   ssh host 'ash-ask "? summarize the last command"'
#   ssh host 'ash-run "ls ~/src/*.py | wc -l"; ash-ask "? what did it print?"'
# ash-run captures bounded (4000 chars), redacted output only when the command
# is policy-allowed; sensitive output is logged as omitted, never captured.

# --- AGENT LOOP v0.1: READ BY src/ash_agent.py (merged in PR #4) ------------
# The loop is reply-only and standalone; the phase-1 shell hooks above never
# read these. See docs/agent-loop.md.

# Session storage. The phase-1 sink writes ASH_TRANSCRIPT_DIR/<session>.jsonl;
# the agent also keeps ~/.local/state/ash/sessions/<session-id>/transcript.jsonl.
# export ASH_SESSIONS_DIR="$HOME/.local/state/ash/sessions"

# One provider call per turn (default: opencode/hy4-flash-free#high).
# export ASH_AGENT_MODEL="opencode/hy4-flash-free#high"
# export ASH_AGENT_TIMEOUT=120
# export ASH_OFFLINE=1          # refuse every remote provider call

# Bounded prompt window: last N turns, hard char cap.
# export ASH_CONTEXT_TURNS=20
# export ASH_PROMPT_MAX_CHARS=12000

# --- PHASE 2 / STILL CONFIG-RESERVED ---------------------------------------
# Everything below documents the intended surface only. Phase 1 never
# intervenes and has no output capture; these do not change execution today.

# Intervention level: L0 | L1 (default) | L2 | L3. See LABELING.md.
# Now read by src/ash_agent.py:propose policy gate (L0 denies every proposal,
# L1 sigil/nl only, L2 adds syntax/not-found fallback, L3 adds two repairs).
# Still RESERVED for the phase-1 zsh hooks, which only log the route.
# export ASH_LEVEL=L1

# Explicit per-line overrides are planned for every level:
#   '? <text>' forces agent,  '! <cmd>' forces shell.
# RESERVED (phase 2): these are currently plain shell text, not interpreted.

# Legacy short provider alias: used by agent loop v0 only when ASH_AGENT_MODEL
# is unset (produces opencode/<provider>#high). The router itself is local.
# export ASH_AGENT_PROVIDER=hy4-flash-free

# Transcript window cap in KB. RESERVED (phase 2); v0 caps chars, not KB, and
# phase 1 still appends unbounded JSONL.
# export ASH_TRANSCRIPT_MAX_KB=8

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
