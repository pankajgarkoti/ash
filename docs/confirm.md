# ash confirm: executing one proposal, exactly as emitted

v0.1 emits `ash_propose` lines but never acts on them. This path adds a single,
explicit way for a human to execute one proposal. The agent still has no command
runner; `ash-confirm` is a separate, opt-in process that the user invokes.

## Syntax

```sh
ash-confirm <proposal-id>                 # session comes from $ASH_SESSION
ash-confirm <proposal-id> --session <id>  # explicit session override
python3 "$ASH_ROOT/src/ash_confirm.py" <proposal-id> --session <id>
```

`ash-confirm` is defined in `zsh/ash.zsh` only when `ASH_AGENT_ENABLED=1`, the
same opt-in that enables `ash-ask`. The proposal id is the `id=` field of the
`ash_propose` line, for example:

```
ash_propose id=p-3f9a1c2d7e40 decision=confirm attempt=1 reason='destructive action always requires explicit confirm, even under '\''?'\''' command='rm -rf ./build'
```

Confirming that line is exactly:

```sh
ash-confirm p-3f9a1c2d7e40
```

There is no command argument. You cannot retype, repair, clip or extend the
command at confirmation time. The command is read back from the session's
pending store, which is written when the proposal is emitted. `python3
src/ash_confirm.py --help` documents an `--assert-command` flag, but it is an
assertion only: if it differs from the stored command, confirmation is refused.

## What confirmation checks, in order

1. **Known id, not spent.** The id must exist in the session's pending store.
   A consumed id is refused; a confirmed action is single use and is never
   silently retried.
2. **Session match.** The stored record must belong to the session used for the
   confirmation. An id from another session is refused.
3. **Command unchanged.** Redaction is mandatory on stdout and in the
   transcript, but a redacted command is not executable (`rm -rf
   /[REDACTED].txt` is not what was proposed). The exact command is kept only
   in `pending.json`, mode 0600. Confirmation verifies its SHA-256 and verifies
   that `clean_and_redact(exact) == stored redacted command`. Any mismatch is
   `changed-command` and refuses.
4. **Attempt cap.** The stored attempt must be in `1..MAX_ATTEMPTS` (2). A
   spent cap refuses with `spent-cap`.
5. **Policy re-check.** `ash_policy.decide()` runs again at execution time with
   the stored level, trigger and exact command. A `deny` verdict, or a verdict
   that differs from the one recorded when the proposal was emitted, refuses.
   Destructive and outward actions stay `confirm` at every level that admits
   proposals; nothing becomes automatically executable because it was confirmed
   once before.

Refusals append an `agent_confirm` row with `acted:false`, `outcome:"refused"`
and a reason. No command runs. The CLI exits 3 for a refusal, 2 when the agent
path is disabled, 1 for a failed execution and 0 only for a successful one.

## What execution records

The exact command runs once via `/bin/sh -c` from `default_runner()` in
`src/ash_confirm.py`, in the current directory unless `--cwd` is given. Before
it runs, the pending record is consumed under a lock. Afterward the session
transcript gets one row, for example:

```json
{"ts":"...","kind":"agent_exec","action":"confirm","acted":true,
 "id":"p-3f9a1c2d7e40","session":"my-session","outcome":"ok",
 "reason":"confirmed command ran","decision":"confirm","attempt":1,
 "command":"rm -rf ./build","command_sha256":"<sha256 of the exact command>",
 "exit_code":0,"output":""}
```

`command` and `output` still pass through `clean_and_redact`, so a secret or a
long path in the exact command is redacted in the transcript and in the tagged
`ash_confirm` line on stdout. `command_sha256` binds the row to the exact text
that ran without printing that text. The exact command exists only in the 0600
side-car, and that entry is removed before execution.

## Safety rules

- The default path stays `acted:false`. Emitting a proposal never runs it.
- Only an explicit `ash-confirm <id>` can execute, and only once per id.
- No caller-supplied command text is ever executed. `--assert-command` can only
  refuse, never substitute.
- Policy is re-checked at execution time, not just at proposal time.
- Unknown ids, wrong sessions, changed commands, spent caps and changed policy
  all refuse before any process starts.
- Every outcome is durable in the transcript; redaction is unchanged.

See `docs/agent-loop.md` for the proposal gate and `docs/e2e.md` for the
offline harness. Unit and integration coverage lives in
`tests/test_ash_confirm.py`.
