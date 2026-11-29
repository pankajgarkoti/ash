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

## What it records

`~/.local/state/ash/sessions/<session>.jsonl`, one JSON object per line:

- `command_start` — ts, cwd, redacted command text, router decision
- `command_end` — ts, cwd, exit code, duration, same command text

The router decision is `{label, confidence, via, hybrid, cnn}`. The shipped combo is
`hybrid + CNN` (PR #2): eval FP 0.36%, probe FP 0.41%, eval recall 86.55%, honest
recall 69.88%. Confidence is logged, not acted on.

Output is **not** captured in phase 1; nothing tool-shaped becomes a permanent log.

## Components

- `src/ash_router.py` — local Unix-socket daemon; loads the combo artifacts once.
- `src/ash_router_client.py` — stdlib client used by ZLE; auto-starts the daemon.
- `src/ash_sink.py` — redacted, locked JSONL appender.
- `zsh/ash.zsh` — `accept-line` widget plus `preexec`/`precmd` hooks.

Latency note: the client is stdlib-only (~tens of ms); the daemon pays the torch/tiny
model load once. If the socket is missing, the first line pays startup cost.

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
