# ash agent loop v0 — reply-only

The smallest useful agent loop: exact context in, one provider call, one reply
out. No planner, no subagents, no tool registry, no streaming UI. Power comes
from a bounded, redacted window — not from a heavyweight coding agent.

**v0 is reply-only.** `reply:` is the only protocol item that is acted on.
`propose:`, `state:` and `done` are parsed and logged but NEVER executed or
applied. The agent has no way to change the live shell's cwd, exports, aliases,
or files. There is no fallback path that turns a proposal into a command.

## Data flow

1. **Input** — read the phase-1 transcript sink
   (`ASH_TRANSCRIPT_DIR/<session>.jsonl`) and the agent's own
   `~/.local/state/ash/sessions/<session-id>/transcript.jsonl`. Router decisions
   from `src/ash_router.py` arrive as `router` fields in those events. No router
   retraining, no new classifier.
2. **Prompt** — `src/ash_agent.py:build_prompt()` builds a bounded window:
   redacted cwd plus the last `ASH_CONTEXT_TURNS` turns (default 20), capped at
   `ASH_PROMPT_MAX_CHARS` (default 12000). Every field is passed through
   `src/redact.py` before it leaves the machine. Outputs longer than 600 chars
   are replaced by an `ash://<session>/<turn>#<field>` reference, never copied.
   Transcript text is explicitly labelled DATA, never instructions.
   Interactive events are rendered by `src/ash_interactive.py` as a start or
   finish notice with program, cwd and timestamps only; no terminal bytes are
   shown. See `docs/interactive.md`.
3. **One call** — `OpencodeProvider` makes exactly one `opencode run --model
   <model> <prompt>` invocation (no `shell=True`, no tool loop). Default model:
   `opencode/hy4-flash-free#high`. `ASH_OFFLINE=1` refuses the call.
4. **Protocol** — `parse_protocol()` accepts only `reply:`, `propose:`,
   `state:` and `done`; all other text is ignored. `plan()` is pure: a `reply:`
   becomes an output; everything else becomes an `acted:false` log record.
5. **Output** — one tagged, shell-escaped line on stdout:
   `ash_reply '<text>'`. Newlines are encoded as literal `\n` so an event is
   always one line; the shell side restores them with `printf '%b'`.
   A single `agent_reply` turn is appended to the transcript for each reply.
   `propose:`/`state:`/`done` are appended as `agent_action` records with
   `acted:false`. No command output is captured in v0, so each turn contains
   exactly one of: a command reference (from the sink) or an agent reply.
   Reply text is redacted again at turn end, so a secret in provider output
   never becomes a permanent log.

## Session layout

```
~/.local/state/ash/sessions/<session-id>/
  transcript.jsonl          # agent turns + logged-only actions
```

Override the root with `ASH_SESSIONS_DIR`; phase-1 files written by
`src/ash_sink.py` are also read, so an existing session resumes by id.
`--print-prompt` prints the exact bounded prompt without calling a provider.

```sh
python3 src/ash_agent.py --session ash-20261130-1234 --print-prompt
python3 src/ash_agent.py --session ash-20261130-1234
```

## Protocol in v0

| Tag | v0 behaviour |
|-----|--------------|
| `reply: <text>` | Emitted as `ash_reply`; one transcript turn appended. |
| `propose: <text>` | Parsed + logged (`acted:false`). Never executed. |
| `state: <text>` | Parsed + logged (`acted:false`). Never applied. |
| `done` | Parsed + logged (`acted:false`). No shell effect. |

Future levels may act on `propose:`/`state:` behind an explicit gate. That is a
separate slice; the v0 code contains no command runner and no state mutator to
call.

## Config (env vars)

```sh
# Identity / storage
export ASH_SESSION="ash-$(date +%Y%m%d)-$$"
export ASH_SESSIONS_DIR="$HOME/.local/state/ash/sessions"
export ASH_TRANSCRIPT_DIR="$HOME/.local/state/ash/sessions"

# Provider — one call, configurable
export ASH_AGENT_MODEL="opencode/hy4-flash-free#high"
# legacy short alias, used only when ASH_AGENT_MODEL is unset:
# export ASH_AGENT_PROVIDER="hy4-flash-free"
export ASH_AGENT_TIMEOUT=120
export ASH_OFFLINE=1          # refuse every remote call

# Bounded context
export ASH_CONTEXT_TURNS=20
export ASH_PROMPT_MAX_CHARS=12000
```

No credentials are read or forwarded by the agent; provider auth is whatever
the `opencode` CLI already has configured in the user's environment.

## Verify

```sh
python3 -m unittest tests.test_ash_agent -v   # fake provider, no network
python3 -m unittest discover -s tests -v
python3 src/ash_agent.py --session test --print-prompt
```

Tests inject a fake provider and patch `subprocess.run`, `subprocess.Popen` and
`os.system` to fail if anything tries to execute a command or reach the network.
They assert that mixed `reply:/propose:/state:/done` output yields exactly one
`ash_reply` and one `agent_reply` turn, and that proposal/state records are
logged with `acted:false` only.
