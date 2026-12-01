# ash agent loop v0.3: full execution at L1+, deny-all at L0

The smallest useful agent loop: exact context in, one provider call per turn,
bounded self-stop. No planner, no subagents, no tool registry, no streaming UI.
Power comes from a bounded, redacted window, not from a heavyweight coding
agent.

The default is still one turn, so existing callers do not change silently.
`--turns N` or `ASH_TURNS=N` opts into a bounded multi-turn loop. The hard
maximum is 8 turns; larger values are capped and values below 1 are treated as
1. A non-integer is an explicit error, not a silent fallback.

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
python3 src/ash_agent.py --session ash-20261130-1234 --turns 4
```

## Protocol in v0.3

| Tag | Behaviour |
|-----|-----------|
| `reply: <text>` | Emitted as `ash_reply`; one transcript turn appended. |
| `propose: <text>` | Policy-gated as `ash_propose` on every turn; at L1+ `allow` and `confirm` execute the exact command immediately. |
| `state: <text>` | Parsed + logged (`acted:false`). Never applied. |
| `done` | Parsed + logged (`acted:false`). In multi-turn mode it is a genuine self-stop: no further provider call. |
| `ash_exec` | Emitted after an execution: id, decision, attempt, outcome, exit code, redacted command and output. |
| `ash_done` | Emitted once in multi-turn mode: `turns`, `max_turns` and the stop reason (`done` or `max-turns`). The zsh bridge relays this tagged line for sourcing into shell parameters. |

## Bounded multi-turn loop

Selection and bounds:

- `--turns N` on `src/ash_agent.py`, or `ASH_TURNS=N` in the environment.
  The CLI flag wins. The default is 1, so a one-shot caller sees no change.
- Hard maximum `MAX_AGENT_TURNS = 8`. Larger values are capped, values below 1
  become 1, and a non-integer is an explicit error.
- Exactly one provider call per turn. The next prompt is built from the same
  session after the previous turn's actions and audit rows are written, so the
  model sees what it already did.

Stop semantics:

- A `done` tag ends the loop immediately. No additional provider call is made.
  One `ash_done` line is emitted with `reason=done` and the number of turns
  actually run.
- If no `done` arrives, the loop ends at `N` with `reason=max-turns`. This is
  never a silent stop: the same `ash_done` line and transcript record are
  written.
- In one-turn mode neither the `ash_done` line nor the turn audit rows are
  emitted, which keeps existing callers byte-for-byte compatible.

Audit and safety:

- Each multi-turn run writes `agent_turn_start`, one `agent_turn_end` per turn
  and one `agent_done` record to the agent transcript and the redacted sink.
  Action, reply and exec records carry a `turn` field. The sink copy uses the
  identical JSON line, so `read_events()` de-duplicates it and attempt counting
  cannot be doubled.
- Every proposal goes through `decide()` again on every turn at the current
  level. L1 to L3 keep full authority; L0 denies. Attempts are counted per
  exact command, not per session: a second, distinct command in the same task
  or a later turn starts at attempt 1 and gets its own decision and execution.
- An exact command already run in this invocation is never run a second time.
  The later proposal is still gated and logged, with `duplicate:true` and
  `executed:false`, and its pending side-car is consumed rather than left
  replayable.
- `state:` is logged only, on every turn. Nothing from it mutates shell or
  agent state. All tagged and transcript fields pass through the same redactor
  as the one-shot path.

Fork bridge path: `src/ash_shell.py:ask()` resolves `ASH_TURNS` (or an explicit
`turns` argument) and passes it into `ash_agent.run()`. The zsh fork's
`ash_exec_bridge.py` calls `shell.ask(...)` from the ash repo, so exporting
`ASH_TURNS` in the playground selects multi-turn there without a fork or C
builtin change. `ash_shell.py --turns N` is the CLI equivalent for direct
shell-path calls.

### Playground example

Set the variable in the rc that launches the playground zsh, **before** the
fork's `ash.zsh` is sourced. The C builtin spawns the bridge as a child, so the
bridge and the ash loop inherit the exported value:

```sh
# rc used to launch the playground zsh
export ASH_TURNS=3
export ASH_ASK_TIMEOUT=180      # total builtin wait must cover all turns
source "$HOME/Desktop/code/ash-zsh/ash/ash.zsh"
```

Then issue one multi-step ask, either through the `Ctrl-X a` widget or as a
direct call:

```sh
ash-ask '? In scratch/note.txt, add a line called SECOND, then add a line called THIRD, then report the line count and stop.'
```

For a one-off shim call, prefix the command instead of editing the rc:

```sh
ASH_TURNS=3 ash-ask '? In scratch/note.txt, add SECOND, then THIRD, then report the line count and stop.'
```

Expected evidence that the loop actually ran multiple turns:

- the sink `agent_query` row has `"turns": 3`;
- the session transcript has `agent_turn_start` and `agent_turn_end` rows for
  each turn, and action/reply/exec rows carry a `turn` field;
- there is exactly one `agent_done` row with `reason` `done` or `max-turns`;
- stdout has one `ash_done turns=N max_turns=3 reason=...` line.

If the sink still says `"turns": 1`, `ASH_TURNS` is not present in the bridge
process environment. Check `echo "$ASH_TURNS"` in the same shell before
pressing Enter; unset or empty means the one-turn default stays in force. The
builtin's total wait is `ASH_ASK_TIMEOUT`, so raise it to cover the turns; the
per-turn provider budget should be divided out of that total.

In multi-turn mode the agent emits one canonical `ash_reply` block after the
last turn instead of one reply line per turn. It contains the model replies and
every execution in order, each with its own command, exit code and redacted
output:

```
[ash executed] 3 command(s), in order:
1. echo FOURTH >> scratch/note.txt
   exit=0 (ok)
2. echo FIFTH >> scratch/note.txt
   exit=0 (ok)
3. wc -l scratch/note.txt
   exit=0 (ok)
   3 scratch/note.txt
[ash done] turns=2 reason=done
```

Only the summary line uses the `[ash executed]` header, so the bridge's
duplicate-header guard cannot drop later commands. Output lines are indented so
its duplicate-detail guard cannot drop them. The first `ash_reply` is this
whole block, and because it contains `[ash executed]` the bridge relays it
verbatim rather than composing a second summary from the first proposal and the
last execution. One Enter therefore leaves one persistent block with correctly
paired results. One-turn callers keep their original per-reply lines.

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
  attempts for the same exact command. A third proposal of that command is
  `deny` and runs nothing. Distinct commands each start at attempt 1.

Destructive and outward actions keep the `confirm` decision at every level that
admits proposals, even under an explicit `?`. Under this authority `confirm`
means "execute now with no human step", not "wait for approval". There is no
silent semantic retry: each proposal gets its own `ash_propose` line, its own
`ash_exec` line where admitted, and its own transcript records. `attempt` counts
repeats of the exact same command within the session, so a multi-turn task with
two different write commands shows `attempt=1` for both. Repeating one command
advances 1, 2, 3; the third is denied, and an exact command already run in this
invocation is never run twice.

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

# Agent loop: 1 turn by default, up to 8 (CLI --turns overrides)
export ASH_TURNS=1

# Policy gate (CLI --level / --trigger override)
export ASH_LEVEL=L1           # L0..L3; defaults to L1 when unset
```

No credentials are read or forwarded by the agent; provider auth is whatever
the `opencode` CLI already has configured in the user's environment.

## Verify

```sh
python3 -m unittest tests.test_ash_agent -v        # fake provider + fake runner
python3 -m unittest tests.test_ash_multi_turn -v   # self-stop, bound, gate, audit
python3 -m unittest tests.test_ash_shell -v        # ASH_TURNS pass-through
python3 -m unittest discover -s tests -v
python3 src/e2e_harness.py                    # offline replay, recording runner
python3 src/ash_agent.py --session test --print-prompt
```

Tests inject a fake provider and a recording runner, and patch
`subprocess.run`, `subprocess.Popen`, `subprocess.call`,
`subprocess.check_output`, `os.system` and `os.popen` to fail if anything tries
to use the host shell. They assert the decision-to-execution mapping at every
level, that `deny` and L0 never execute, that destructive and outward commands
at L1-L3 execute exactly once with `acted:true`, that the two-attempt cap holds
for repeated exact proposals while distinct commands each get attempt 1, and
that redaction covers the exec line and its output. The e2e harness injects
a recording runner so fixture commands are never run on the host; an
`agent_exec` row with `acted:true` is expected only for L1+ `allow`/`confirm`.
Destructive commands are proven only inside the disposable VM.
