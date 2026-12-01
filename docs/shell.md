# ash shell layer — phase 1

The phase-1 hooks add observability only. The router reports what it would do;
**the hooks start no agent and reroute no command**. Every accepted line still
executes normally. A separate, explicit opt-in agent path (`ash-ask`) and its
non-interactive command wrapper (`ash-run`) are described below.

## Install (per shell)

Interactive zsh, add to `~/.zshrc`:

```sh
export ASH_ROOT="$HOME/Desktop/code/ash"
source "$ASH_ROOT/zsh/ash.zsh"
```

Non-interactive and plain SSH, install the shims once:

```sh
ASH_ROOT="$HOME/Desktop/code/ash" "$ASH_ROOT/bin/ash-install.sh"
```

That links `ash-ask` and `ash-run` into `~/.local/bin` (already on the default
PATH), writes `~/.config/ash/env` with the opt-in `ASH_AGENT_ENABLED=1`, and
sets `BASH_ENV` in `~/.ssh/environment` so non-interactive bash can log commands.
For sshd to honour `~/.ssh/environment`, set `PermitUserEnvironment yes` in
`sshd_config`. The gate is unchanged: without `ASH_AGENT_ENABLED=1` the shim
exits 2 and the Python entry point refuses to run.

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
- `ni_command` — one redacted command observed by a non-interactive DEBUG trap
  (`BASH_ENV` in bash or `TRAPDEBUG` in zsh). No PTY, no interactive hook. The
  automatic log is pruned to the newest 200 lines once it passes 300, and the
  agent's prompt window is independently capped by `ASH_CONTEXT_TURNS`.
- `command_end` from `ash-run` — additionally carries `output` (bounded to 4000
  chars, then redacted), `output_risk` and `output_decision`. If the pure policy
  would not allow the command at the current level, no output is stored: the
  event carries `output_omitted=unconfirmed-sensitive` instead.

Redaction is applied to the command text, the cwd, captured output and every
string inside the parsed router decision before the JSONL line is written.
`src/redact.py::clean_and_redact` is the single source of truth.

The router decision is `{label, confidence, via, hybrid, cnn}`. The shipped combo is
`hybrid + CNN` (PR #2): eval FP 0.36%, probe FP 0.41%, eval recall 86.55%, honest
recall 69.88%. Confidence is logged, not acted on.

### Two real shell paths, no caveats

Interactive zsh keeps the proven `preexec`/`precmd` sink under a PTY. Nothing
about that path changed.

Plain SSH has no PTY, so those hooks do not fire. Two stock mechanisms cover
it. A `TRAPDEBUG` hook in `zsh/ash.zsh` records each typed command in a
non-interactive zsh as `ni_command`, so a later `ash-ask` has shell history.
Non-interactive bash gets the same stock `DEBUG` trap through `BASH_ENV` where
the shell honours it. Independent of startup-file behaviour, `ash-run` is the
guaranteed plain-SSH path: it executes a user-typed command, prints its
redacted, bounded output, and records a normal `command_start`/`command_end`
pair with the output attached:

```sh
ssh host 'ash-run "ls ~/src/*.py | wc -l"; ash-ask "? What did the count print?"'
```

`ash-ask` works directly from bash too:

```sh
ssh host 'ash-ask "? Reply with exactly NI-OK and nothing else."'
```

`ash-run` never runs agent output. It runs only what the user typed. Output is
attached only when `ash_policy.decide()` would allow the command at the current
level with a `sigil` trigger. Destructive, outward, and L1 state-changing
commands are logged as text only, so an unconfirmed sensitive command's output
never reaches the transcript or the provider prompt.

Interactive programs (editors, `ssh`, REPLs, pagers, `htop`) are opaque: the
sink emits `interactive_start` / `interactive_end` instead of a command event
for them, with program, cwd and timestamps only. No screen bytes are read or
stored. A bounded registry marks commands accepted inside an opaque window as
nested. See `docs/interactive.md`.
## Agent output events

The standalone agent loop writes tagged, single-line events to stdout:
`ash_reply '<text>'` for a reply and `ash_propose decision=... attempt=...
reason='...' command='...'` for a policy-gated proposal. The latter is a
display and audit event; the standalone agent loop that emits it executes
admitted proposals itself at L1+. It carries a decision of `allow`, `confirm`
or `deny`, a reason, an attempt number capped at two, and a shell-escaped
command. **The stock shell hooks never execute the command field from
`ash_propose`.** Newlines are encoded as literal `\n`; use `printf '%b'` only
when displaying the text. See `docs/agent-loop.md` for the decision-to-execution
mapping and policy rules.

## Components

- `src/ash_router.py` — local Unix-socket daemon; loads the combo artifacts once.
- `src/ash_router_client.py` — stdlib client. `--warm` is run in the background at
  source time; `--no-start` is the non-blocking path used by `preexec`.
- `src/ash_sink.py` — redacted, locked JSONL appender; detects interactive
  commands and emits only opaque start/end events for them.
- `src/ash_interactive.py` — detection, bounded opaque registry and safe
  agent-facing rendering; no screen-byte capture.
- `src/ash_ni.py` — non-interactive command log and bounded, redacted,
  policy-checked output capture.
- `src/ash_agent.py` — renders `ni_command`, `output` and the omission marker
  into the bounded prompt; all fields are redacted first.
- `zsh/ash.zsh` — stock `preexec`/`precmd` hooks for interactive shells plus a
  stock `TRAPDEBUG` log for non-interactive zsh. No ZLE widget and no `bindkey`
  overrides. The accepted interactive line comes from `$1` in `preexec`.
- `config/ash-bash-env.sh` — stock bash `DEBUG` trap for non-interactive bash.
- `bin/ash-ask`, `bin/ash-run`, `bin/ash-install.sh` — the shim, the wrapper,
  and the one-shot installer.

Latency note: the client is stdlib-only (~tens of ms); the daemon pays the
torch/tiny model load once and is warmed in the background when the file is
sourced. If the socket is not ready when a command is accepted, the decision is
skipped — `preexec` never starts a daemon and never waits for one. The DEBUG
logger is stdlib-only and silences its own errors, so it cannot break a prompt.

## Why not a zsh fork

This uses stock zsh and bash hooks, so there is no fork to rebase against
upstream. Deeper seams (`ash_*` builtins, router IPC inside zsh) remain a patch
set for phase 2+ if they become necessary. Output capture is deliberately a
user-typed wrapper (`ash-run`), not a shell fork: it keeps the opt-in boundary
explicit and keeps raw bytes out of a permanent log.

## Verify

```sh
python3 -m unittest discover -s tests -v
python3 src/ash_router.py --text 'how do I undo the last commit'
zsh -n zsh/ash.zsh
python3 -m unittest tests.test_ash_ni -v
python3 src/e2e_harness.py --clean-only
```

Real SSH proof (VM at `pilot@127.0.0.1:2222`):

```sh
ssh -p 2222 pilot@127.0.0.1 'ash-ask "? Reply with exactly NI-OK and nothing else."'
ssh -p 2222 pilot@127.0.0.1 \
  'ASH_SESSION=ssh-proof ash-run "ls ~/ash-live/src/*.py | wc -l" >/dev/null; ASH_SESSION=ssh-proof ash-ask "? What did the count print? Reply with just the number."'
```
