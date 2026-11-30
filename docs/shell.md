# ash shell layer — phase 1

Phase 1 adds observability only. The router reports what it would do; **no agent
is started and no command is rerouted**. Every accepted line still executes
normally.

## Install (per shell)

Add to `~/.zshrc`:

```sh
export ASH_ROOT="$HOME/Desktop/code/ash"
source "$ASH_ROOT/zsh/ash.zsh"
```

Optional:

```sh
export ASH_TRANSCRIPT_DIR="$HOME/.local/state/ash/sessions"
export ASH_SESSION="ash-$(date +%Y%m%d)-$$"
export ASH_ROUTER_SOCKET="/run/user/$(id -u)/ash-router.sock"
```

The phase-1 hooks read only `ASH_ROOT`, `ASH_SESSION`, `ASH_TRANSCRIPT_DIR` and
`ASH_ROUTER_SOCKET`. The standalone agent loop v0.1 (not wired into these
hooks) reads `ASH_SESSIONS_DIR`, `ASH_AGENT_MODEL`, `ASH_AGENT_PROVIDER`,
`ASH_AGENT_TIMEOUT`, `ASH_OFFLINE`, `ASH_CONTEXT_TURNS`,
`ASH_PROMPT_MAX_CHARS` and `ASH_LEVEL`; see `docs/agent-loop.md`.
`ASH_TRANSCRIPT_MAX_KB` and `ash_redact_patterns` remain config-reserved.
Redaction patterns live in `src/redact.py`.

## What it records

`~/.local/state/ash/sessions/<session>.jsonl`, one JSON object per line:

- `command_start` — ts, redacted cwd, redacted command text, redacted router decision
- `command_end` — ts, redacted cwd, exit code, duration, same command text

Redaction is applied to the command text, the cwd and every string inside the
parsed router decision before the JSONL line is written.

The router decision is `{label, confidence, via, hybrid, cnn}`. The shipped combo is
`hybrid + CNN` (PR #2): eval FP 0.36%, probe FP 0.41%, eval recall 86.55%, honest
recall 69.88%. Confidence is logged, not acted on.

Output is **not** captured in phase 1; nothing tool-shaped becomes a permanent log.

Interactive programs (editors, `ssh`, REPLs, pagers, `htop`) are opaque: the
sink emits `interactive_start` / `interactive_end` instead of a command event
for them, with program, cwd and timestamps only. No screen bytes are read or
stored. A bounded registry marks commands accepted inside an opaque window as
nested. See `docs/interactive.md`.
## Agent output events

The standalone agent loop writes tagged, single-line events to stdout:
`ash_reply '<text>'` for a reply and `ash_propose decision=... attempt=...
reason='...' command='...'` for a policy-gated proposal. The latter is a
display and approval event for a future shell layer. It carries a decision of
`allow`, `confirm` or `deny`, a reason, an attempt number capped at two, and a
shell-escaped command. **The shell layer must never execute the command field
from `ash_propose`.** Newlines are encoded as literal `\n`; use `printf '%b'`
only when displaying the text. See `docs/agent-loop.md` for the policy rules.

## Components

- `src/ash_router.py` — local Unix-socket daemon; loads the combo artifacts once.
- `src/ash_router_client.py` — stdlib client. `--warm` is run in the background at
  source time; `--no-start` is the non-blocking path used by `preexec`.
- `src/ash_sink.py` — redacted, locked JSONL appender; detects interactive
  commands and emits only opaque start/end events for them.
- `src/ash_interactive.py` — detection, bounded opaque registry and safe
  agent-facing rendering; no output capture.
- `zsh/ash.zsh` — stock `preexec`/`precmd` hooks only: no ZLE widget and no
  `bindkey` overrides. The accepted line comes from `$1` in `preexec`.

Latency note: the client is stdlib-only (~tens of ms); the daemon pays the
torch/tiny model load once and is warmed in the background when the file is
sourced. If the socket is not ready when a command is accepted, the decision is
skipped — `preexec` never starts a daemon and never waits for one.

## Why not a zsh fork

This uses stock zsh hooks, so there is no fork to rebase against upstream. Deeper
seams (output capture, `ash_*` builtins, router IPC inside zsh) remain a patch set
for phase 2+ if they become necessary.

## Verify

```sh
python3 -m unittest discover -s tests -v
python3 src/ash_router.py --text 'how do I undo the last commit'
zsh -n zsh/ash.zsh
```
