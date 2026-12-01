# ash agent loop v0.2: full execution at L1+, deny-all at L0

The smallest useful agent loop: exact context in, one provider call, one reply
out. No planner, no subagents, no tool registry, no streaming UI. Power comes
from a bounded, redacted window, not from a heavyweight coding agent.

**This is full autonomous execution authority.** At L1, L2 and L3 the agent
executes the command it emits, including state-changing, destructive and
outward commands, with no confirmation step. An `allow` or `confirm` policy
decision both lead to execution; `deny` blocks it. L0 stays deny-all. The owner
(Pankaj Garkoti, 1 Dec 2026) explicitly chose this level of authority and
accepted the risk. `state:` and `done` remain parsed and logged but never
applied.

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
   Transcript text is explicitly labelled DATA, never instructions. Interactive
   events are rendered by `src/ash_interactive.py` as a start or finish notice
   with program, cwd and timestamps only; no terminal bytes are shown. See
   `docs/interactive.md`. The prompt states plainly that admitted proposals run
   immediately and that L0 denies everything.
3. **One call**: `OpencodeProvider` makes exactly one `opencode run --model
   <model> <prompt>` invocation (no `shell=True`, no tool loop). Default model:
   `opencode/hy4-flash-free#high`. `ASH_OFFLINE=1` refuses the call.
4. **Protocol**: `parse_protocol()` accepts only `reply:`, `propose:`,
   `state:` and `done`; all other text is ignored. `plan()` is pure: a `reply:`
   becomes an output, a `propose:` becomes a policy decision, and everything
   else becomes an `acted:false` log record.
5. **Output and execution**: tagged, shell-escaped lines on stdout. `reply:`
   produces `ash_reply '<text>'`. `propose:` produces `ash_propose id=...
   decision=... attempt=... reason='...' command='...'`. The `id` is stable and
   session scoped. If the decision is `allow` or `confirm` and the level is not
   L0, the exact command is executed immediately, producing one `ash_exec
   id=... outcome=... exit_code=...` line and one `agent_exec` transcript row
   with `acted:true`. A single `agent_reply` turn is appended per reply.
   Proposals are appended as `agent_action` records with `acted:false` plus
   `id`, `decision`, `reason`, `risk`, `attempt` and an `executed` flag. Reply,
   proposal, execution output and command text are redacted again before they
   reach a visible surface, so a secret in provider output or command output
   never becomes a permanent log or a tagged shell line.

## Session layout

```
~/.local/state/ash/sessions/<session-id>/
  transcript.jsonl          # agent turns, decisions and execution outcomes
  pending.json              # 0600 exact-command side-car, keyed by proposal id
```

Override the root with `ASH_SESSIONS_DIR`; phase-1 files written by
`src/ash_sink.py` are also read, so an existing session resumes by id.
`--print-prompt` prints the exact bounded prompt without calling a provider.

```sh
python3 src/ash_agent.py --session ash-20261130-1234 --print-prompt
python3 src/ash_agent.py --session ash-20261130-1234
python3 src/ash_agent.py --session ash-20261130-1234 --level L3 --trigger repair
```

## Protocol in v0.2

| Tag | Behaviour |
|-----|-----------|
| `reply: <text>` | Emitted as `ash_reply`; one transcript turn appended. |
| `propose: <text>` | Policy-gated as `ash_propose`; at L1+ `allow` and `confirm` execute the exact command immediately. |
| `state: <text>` | Parsed + logged (`acted:false`). Never applied. |
| `done` | Parsed + logged (`acted:false`). No shell effect. |
| `ash_exec` | Emitted after an execution: id, decision, attempt, outcome, exit code, redacted command and output. |

## Proposal policy gate

`src/ash_policy.py` stays pure: no subprocess, no file writes, no state. It
takes the proposed command, an intervention level, a routing trigger and an
attempt number, and returns one of three decisions plus a short reason. It is
still the decision point; only the meaning of its verdicts changed.

Risk classes, highest risk winning when a command chains segments or uses a
substitution:

| Risk | Examples |
|------|----------|
| destructive | `rm -rf`, `find ... -delete`, `git push --force`, `git reset --hard`, `kubectl delete`, `kill -9`, `DROP TABLE` |
| outward | `git push`, `gh pr create`, `curl -X POST`, `ssh`, `scp`, `docker push`, cloud create/start |
| state-changing | `mkdir`, `mv`, `chmod`, `sed -i`, `export`, `> file`, `git commit`, `pip install` |
| read-only | `ls`, `cat`, `git status`, `grep`, `find` without delete |

Rules from `LABELING.md`:

- **L0 shell only:** every proposal is `deny`. Nothing executes, ever.
- **L1 conservative (default):** only an explicit `?` sigil or unmistakable
  natural language admits a proposal. `fallback`, `repair` and `auto` are
  `deny`. State-changing is `confirm` and read-only is `allow`, but both
  execute immediately.
- **L2 balanced:** L1 plus syntax/not-found `fallback`. Read-only and
  state-changing are `allow`; destructive and outward are `confirm`. All four
  execute immediately.
- **L3 adventurous:** L2 plus semantic `repair`, with a hard cap of two
  attempts. A third attempt is `deny` and runs nothing.

Destructive and outward actions keep the `confirm` decision at every level that
admits proposals, even under an explicit `?`. Under this authority `confirm`
means "execute now with no human step", not "wait for approval". There is no
silent semantic retry: each attempt gets its own `ash_propose` line, its own
`ash_exec` line where admitted, and its own transcript records, with `attempt`
1 or 2. The count carries across turns in the same session.

## Execution

`should_execute(level, decision)` in `src/ash_agent.py` is the single mapping:
true only when the level is not L0 and the decision is `allow` or `confirm`.
`emit_outputs()` then:

1. writes the pending side-car with the exact command (0600, keyed by id);
2. emits the redacted `ash_propose` display line;
3. consumes the pending record before running, so an execution is single-use;
4. runs the exact command through the shared `/bin/sh -c` runner (injectable as
   `runner` for tests and the VM proof), once;
5. emits the redacted `ash_exec` line and appends an `agent_exec` row with
   `acted:true`, outcome, exit code, redacted output and the SHA-256 of the
   exact command.

A non-zero exit or a runner exception is recorded as `failed` with
`acted:true`. It is never retried implicitly. No execution happens from a
`deny` decision or at L0.

`ash-confirm` is no longer the execution path. It survives as an optional
manual replay tool for pending records that were never auto-executed; ids that
already ran are refused. See `docs/confirm.md`.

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
python3 -m unittest tests.test_ash_agent -v   # fake provider + fake runner
python3 -m unittest discover -s tests -v
python3 src/e2e_harness.py                    # offline replay, recording runner
python3 src/ash_agent.py --session test --print-prompt
```

Tests inject a fake provider and a recording runner, and patch
`subprocess.run`, `subprocess.Popen`, `subprocess.call`,
`subprocess.check_output`, `os.system` and `os.popen` to fail if anything tries
to use the host shell. They assert the decision-to-execution mapping at every
level, that `deny` and L0 never execute, that destructive and outward commands
at L1-L3 execute exactly once with `acted:true`, that the two-attempt cap holds,
and that redaction covers the exec line and its output. The e2e harness injects
a recording runner so fixture commands are never run on the host; an
`agent_exec` row with `acted:true` is expected only for L1+ `allow`/`confirm`.
Destructive commands are proven only inside the disposable VM.
