# ash confirm: legacy manual replay, not the execution path

Since v0.2 the agent has **full autonomous execution authority at L1+**: an
admitted `propose:` is executed immediately with no confirmation step. The
owner explicitly accepted that risk on 1 Dec 2026. L0 stays deny-all.

`ash-confirm` is no longer required and is not how commands normally run. It
remains available as an optional manual replay tool for a pending proposal that
was never auto-executed, for example a record left by an older build. It refuses
any id that has already run, so it cannot repeat an auto-executed command.

## Syntax

```sh
ash-confirm <proposal-id>                 # session comes from $ASH_SESSION
ash-confirm <proposal-id> --session <id>  # explicit session override
python3 "$ASH_ROOT/src/ash_confirm.py" <proposal-id> --session <id>
```

`ash-confirm` is defined in `zsh/ash.zsh` only when `ASH_AGENT_ENABLED=1`, the
same opt-in that enables `ash-ask`. That flag gates this manual CLI only; it
does not gate the agent's autonomous execution. The proposal id is the `id=`
field of the `ash_propose` line, for example:

```
ash_propose id=p-3f9a1c2d7e40 decision=confirm attempt=1 reason='destructive action executes at L1+' command='rm -rf ./build'
ash_exec id=p-3f9a1c2d7e40 decision=confirm attempt=1 outcome=ok exit_code=0 reason='admitted command ran' command='rm -rf ./build' output=''
```

In normal operation the second line is already present: the command ran in the
agent turn. `ash-confirm p-3f9a1c2d7e40` would now be refused with
`already-executed`. A proposal without an `ash_exec` line is the only replay
candidate.

There is no command argument. You cannot retype, repair, clip or extend the
command at replay time. The command is read back from the session's pending
store, which is written when the proposal is emitted. `python3
src/ash_confirm.py --help` documents an `--assert-command` flag, but it is an
assertion only: if it differs from the stored command, replay is refused.

## What replay checks, in order

1. **Not already run.** The id must have no `agent_exec` row in the session. An
   auto-executed or already confirmed id is refused; a replay is single use.
2. **Known id.** The id must exist in the session's pending store. Auto-execution
   consumes the store entry before running, so those ids fail here too.
3. **Session match.** The stored record must belong to the session used for the
   replay. An id from another session is refused.
4. **Command unchanged.** Redaction is mandatory on stdout and in the
   transcript, but a redacted command is not executable (`rm -rf
   /[REDACTED].txt` is not what was proposed). The exact command is kept only
   in `pending.json`, mode 0600. Replay verifies its SHA-256 and verifies that
   `clean_and_redact(exact) == stored redacted command`. Any mismatch is
   `changed-command` and refuses.
5. **Attempt cap.** The stored attempt must be in `1..MAX_ATTEMPTS` (2). A
   spent cap refuses with `spent-cap`.
6. **Policy re-check.** `ash_policy.decide()` runs again at replay time with
   the stored level, trigger and exact command. A `deny` verdict, or a verdict
   that differs from the one recorded when the proposal was emitted, refuses.
   L0 always denies. Destructive and outward actions keep the `confirm`
   decision, which now means immediate execution rather than a human step.

Refusals append an `agent_confirm` row with `acted:false`, `outcome:"refused"`
and a reason. No command runs. The CLI exits 3 for a refusal, 2 when the agent
path is disabled, 1 for a failed execution and 0 only for a successful replay.

## What replay records

The exact command runs once via the shared `/bin/sh -c` runner in
`src/ash_agent.py`, in the current directory unless `--cwd` is given. Before it
runs, the pending record is consumed under a lock. Afterward the session
transcript gets one row, for example:

```json
{"ts":"...","kind":"agent_exec","action":"confirm","acted":true,
 "id":"p-3f9a1c2d7e40","session":"my-session","outcome":"ok",
 "reason":"confirmed command ran","decision":"confirm","attempt":1,
 "command":"rm -rf ./build","command_sha256":"<sha256 of the exact command>",
 "exit_code":0,"output":""}
```

Normal autonomous execution writes the same kind of row with `action:"auto"`
and `reason:"admitted command ran"`. `command` and `output` pass through
`clean_and_redact`, so a secret or a long path in the exact command is redacted
in the transcript and in the tagged line on stdout. `command_sha256` binds the
row to the exact text that ran without printing that text.

## Safety rules

- Autonomous execution is the default at L1+; no confirmation is required.
- `deny` never executes and L0 is deny-all.
- A replay is single use and refuses ids that already ran.
- No caller-supplied command text is ever executed. `--assert-command` can only
  refuse, never substitute.
- Policy is re-checked at replay time, not just at proposal time.
- Unknown ids, wrong sessions, changed commands, spent caps and changed policy
  all refuse before any process starts.
- Every outcome is durable in the transcript; redaction is unchanged.

See `docs/agent-loop.md` for the decision-to-execution mapping and
`docs/e2e.md` for the offline harness. Unit and replay coverage lives in
`tests/test_ash_agent.py` and `tests/test_ash_confirm.py`.
