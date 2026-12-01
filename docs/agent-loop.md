# ash agent loop v0.1: reply-only with a propose policy gate

The smallest useful agent loop: exact context in, one provider call, one reply
out. No planner, no subagents, no tool registry, no streaming UI. Power comes
from a bounded, redacted window, not from a heavyweight coding agent.

**`reply:` is the only acted-on output, exactly as in v0.** `state:` and `done`
are parsed and logged but never executed or applied. `propose:` is now
classified by a pure policy gate and emitted as a tagged `ash_propose` event
for the shell layer. The agent still has no way to change the live shell's cwd,
exports, aliases, or files. There is no command runner in the loop and no
fallback path that turns a proposal into a command.

## Data flow

1. **Input**: read the phase-1 transcript sink
   (`ASH_TRANSCRIPT_DIR/<session>.jsonl`) and the agent's own
   `~/.local/state/ash/sessions/<session-id>/transcript.jsonl`. Router decisions
   from `src/ash_router.py` arrive as `router` fields in those events. No router
   retraining, no new classifier.
2. **Prompt**: `src/ash_agent.py:build_prompt()` builds a bounded window:
   redacted cwd plus the last `ASH_CONTEXT_TURNS` turns (default 20), capped at
   `ASH_PROMPT_MAX_CHARS` (default 12000). Every field is passed through
   `src/redact.py` before it leaves the machine. Outputs longer than 600 chars
   are replaced by an `ash://<session>/<turn>#<field>` reference, never copied.
   Transcript text is explicitly labelled DATA, never instructions.
   Interactive events are rendered by `src/ash_interactive.py` as a start or
   finish notice with program, cwd and timestamps only; no terminal bytes are
   shown. See `docs/interactive.md`.
3. **One call** — `OpencodeProvider` makes exactly one `opencode run --model
3. **One call**: `OpencodeProvider` makes exactly one `opencode run --model
   <model> <prompt>` invocation (no `shell=True`, no tool loop). Default model:
   `opencode/hy4-flash-free#high`. `ASH_OFFLINE=1` refuses the call.
4. **Protocol**: `parse_protocol()` accepts only `reply:`, `propose:`,
   `state:` and `done`; all other text is ignored. `plan()` is pure: a `reply:`
   becomes an output, a `propose:` becomes a policy decision, and everything
   else becomes an `acted:false` log record.
5. **Output**: tagged, shell-escaped lines on stdout. `reply:` produces
   `ash_reply '<text>'`; `propose:` produces `ash_propose id=... decision=...
   attempt=... reason='...' command='...'`. The `id` is stable and session
   scoped. Newlines are encoded as literal `\n` so an event is always one line.
   A single `agent_reply` turn is appended per reply. Proposals are appended as
   `agent_action` records with `acted:false` plus `id`, `decision`, `reason`,
   `risk` and `attempt`. Reply and proposal text is redacted again at turn end,
   so a secret in provider output never becomes a permanent log or a tagged
   shell line.

## Session layout

```
~/.local/state/ash/sessions/<session-id>/
  transcript.jsonl          # agent turns + logged-only actions and decisions
```

Override the root with `ASH_SESSIONS_DIR`; phase-1 files written by
`src/ash_sink.py` are also read, so an existing session resumes by id.
`--print-prompt` prints the exact bounded prompt without calling a provider.

```sh
python3 src/ash_agent.py --session ash-20261130-1234 --print-prompt
python3 src/ash_agent.py --session ash-20261130-1234
python3 src/ash_agent.py --session ash-20261130-1234 --level L3 --trigger repair
```

## Protocol in v0.1

| Tag | Behaviour |
|-----|-----------|
| `reply: <text>` | Emitted as `ash_reply`; one transcript turn appended. Unchanged from v0. |
| `propose: <text>` | Classified, gated and emitted as `ash_propose id=...`. Never executed by the agent. |
| `state: <text>` | Parsed + logged (`acted:false`). Never applied. |
| `done` | Parsed + logged (`acted:false`). No shell effect. |

## Proposal policy gate

`src/ash_policy.py` is pure: no subprocess, no file writes, no state. It takes
the proposed command, an intervention level, a routing trigger and an attempt
number, and returns one of three decisions plus a short reason.

Risk classes, highest risk winning when a command chains segments or uses a
substitution:

| Risk | Examples |
|------|----------|
| destructive | `rm -rf`, `find ... -delete`, `git push --force`, `git reset --hard`, `kubectl delete`, `kill -9`, `DROP TABLE` |
| outward | `git push`, `gh pr create`, `curl -X POST`, `ssh`, `scp`, `docker push`, cloud create/start |
| state-changing | `mkdir`, `mv`, `chmod`, `sed -i`, `export`, `> file`, `git commit`, `pip install` |
| read-only | `ls`, `cat`, `git status`, `grep`, `find` without delete |

Rules from `LABELING.md`:

- **L0 shell only:** every proposal is `deny`, reason says L0 is shell-only.
- **L1 conservative (default):** only an explicit `?` sigil or unmistakable
  natural language admits a proposal. `fallback`, `repair` and `auto` are
  `deny`. State-changing is `confirm`; read-only is `allow`.
- **L2 balanced:** L1 plus syntax/not-found `fallback`. Read-only is `allow`;
  state-changing is `allow`; destructive and outward are `confirm`. Semantic
  `repair` is still `deny`.
- **L3 adventurous:** L2 plus semantic `repair`, with a hard cap of two
  attempts. A third attempt is `deny` with a cap reason.

Destructive and outward actions are always `confirm`, even under an explicit
`?`, at every level that admits proposals at all. There is no silent semantic
retry: each attempt gets its own `ash_propose` line and its own transcript
record, with `attempt` 1 or 2. The count carries across turns in the same
session.

The `ash_propose` line is a display and approval event for the shell layer,
not an instruction to run. The agent never executes the command field. A human
can execute one proposal with `ash-confirm <id>`; that separate path re-checks
policy and the stored command before running it exactly once. See
`docs/confirm.md` for the syntax and safety rules.

## Config (env vars)

```sh
# Identity / storage
export ASH_SESSION="ash-$(date +%Y%m%d)-$$"
export ASH_SESSIONS_DIR="$HOME/.local/state/ash/sessions"
export ASH_TRANSCRIPT_DIR="$HOME/.local/state/ash/sessions"

# Provider: one call, configurable
export ASH_AGENT_MODEL="opencode/hy4-flash-free#high"
# legacy short alias, used only when ASH_AGENT_MODEL is unset:
# export ASH_AGENT_PROVIDER="hy4-flash-free"
export ASH_AGENT_TIMEOUT=120
export ASH_OFFLINE=1          # refuse every remote call

# Bounded context
export ASH_CONTEXT_TURNS=20
export ASH_PROMPT_MAX_CHARS=12000

# Policy gate (CLI --level / --trigger override)
export ASH_LEVEL=L1           # L0..L3; defaults to L1 when unset
```

No credentials are read or forwarded by the agent; provider auth is whatever
the `opencode` CLI already has configured in the user's environment.

## Verify

```sh
python3 -m unittest tests.test_ash_agent -v   # fake provider, no network
python3 -m unittest discover -s tests -v
python3 src/ash_agent.py --session test --print-prompt
```

Tests inject a fake provider and patch `subprocess.run`, `subprocess.Popen`,
`subprocess.call`, `subprocess.check_output`, `os.system` and `os.popen` to fail
if anything tries to execute a command or reach the network. They assert that
a mixed `reply:/propose:/state:/done` response still emits exactly one reply
and that every proposal is a gated `ash_propose` event with `acted:false`.
Cases cover all four risk classes, all four levels, destructive and outward
actions under an explicit `?`, and the two-attempt cap with no silent retry.
