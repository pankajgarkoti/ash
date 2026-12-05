# Agent delivery doc audit, 5 Dec 2026

Scope: active ash repo documentation only. Orchestrator briefs, notes and MAGI
were not edited. `docs/agent-loop.md` was checked but not changed here; it is
covered by the separate `ashdocslim` "Minimal agent-loop doc fix" task.
No code or shell behavior was changed.

## Ground truth from current `orch`

Source: `/home/pankajgarkoti/Desktop/notes/orchestrator/system/bin/orch`, read
on 5 Dec 2026 at 99,662 bytes. Exact lines:

`:355-362`

```python
def ash_delivery_line(text):
    """Return the plain line typed into an ash/zsh agent pane.

    The router must see the real prompt first. Wrapping it in ash-call-agent
    turns the prompt into a shell command, so router misclassifications are
    hidden in the transcript and never get fixed. Do not add a wrapper here.
    """
    return text
```

`:1660-1664`, `:1669-1677`, `:1680-1684`, `:1692-1695`

```python
def drive_tell(args):
    """Deliver TEXT by ledger SID via the prompt API first (confirmed via server
    truth). tmux send-keys is the last resort, used ONLY when the API never
    accepted the message ('impossible:...', reason bus-logged). An accepted but
    unconfirmed POST never falls through (would double-deliver)."""
    if r["adapter"] == "ash":
        text = ash_delivery_line(text)
        ...
        subprocess.run(["tmux", "send-keys", "-t", r["pane"], "-l", text])
    if r["adapter"] == "opencode" and r["sid"]:
        where, detail = _api_deliver(r["sid"], text, cwd=r.get("cwd"))
        if where == "api":
            print(f"{r['name']}: told via api ({detail})")
            return
    subprocess.run(["tmux", "send-keys", "-t", r["pane"], "-l", text])
```

`:210-212`

```python
    atype = opt(args, "--type", os.environ.get("ORCH_DEFAULT_TYPE", "ash"))
    if atype not in ("opencode", "ash"):
        sys.exit(f"unknown --type {atype!r}; expected opencode or ash")
```

`:1388-1389`, `:1416-1422` (ledger first, then resume command):

```python
    """Resolve NAME -> dict(pane, adapter, sid, cwd). SID comes from the LEDGER first
    (pane -s flag is fallback only). Errors when unknown/dead."""
    if sid and sid.startswith("ash_"):
        adapter = "ash"
    # An ash agent pane is a plain zsh shell. Detect it from the ledger resume
    # command too, so a missing or non-ash SID cannot send raw prompt text to a
    # shell where a trailing '?' would be expanded as a glob.
    if resume_cmd and "zsh -i" in resume_cmd and "ASH_ZDOTDIR" not in resume_cmd and "ash-orch-" in resume_cmd:
        adapter = "ash"
```

## Rule

Agents are not assumed ash. `orch spawn` defaults to ash through
`ORCH_DEFAULT_TYPE` at orch `:210`, but `--type opencode` opts out at `:210-212`,
and `drive_resolve` decides the adapter from the ledger row and resume command
at `:1387-1433`, never from the name of the pane. Delivery is plain text:
`ash_delivery_line` returns the prompt unchanged with the instruction "Do not
add a wrapper here" at `:355-362`, the ash path sends that text with
`tmux send-keys` at `:1674`, and the opencode path uses the prompt API by ledger
SID with `send-keys` only as the documented last resort at `:1660-1695`. Check
the ledger before sending: a raw prompt typed into a pane merely assumed to be
ash could run as shell input or have a trailing `?` glob-expanded, which is why
`drive_resolve` takes SID and adapter from the ledger first at `:1388-1389`.

## Files checked

| File | Exact stale line or citation | Correction | Orch line that proves it |
|---|---|---|---|
| `README.md` | None. `:67` says "Ash shells can act as orchestrator agents with `orch spawn ... --type ash`", which is an opt-in type, not a default or an assumption. | No change. | `:210-212` |
| `README.ash.md` | None. `:39` points to `docs/agent-loop.md#orch-agent-mode` for brief delivery. The pointer is valid; the target section is handled by `ashdocslim`. | No change. | `:355-362` |
| `config/ashrc.example.sh`, `config/ashrc.sample`, `config/ash-env.sh`, `config/ash-bash-env.sh` | None. These describe shell env vars and provider defaults, not orchestrator agent type or delivery. | No change. | n/a |
| `docs/agent-loop.md` (checked, owned by `ashdocslim`, not edited here) | `:605` says the start check sends `ash-call-agent "Read <brief> and do it."` to the pane. `:607` says "Ash is the default agent type during the trial." | Should read that the start check sends the plain brief text from `ash_delivery_line`, and that ash is the `ORCH_DEFAULT_TYPE` default with `--type opencode` as the opt out, not a blanket assumption. Handed off to `ashdocslim`. | `:355-362`, `:1674`, `:210-212` |
| `docs/ash-agent-best-practices.md` | `:59` cited `orch:361-370` for `ash_delivery_line`, `:1372-1379` for ash-pane detection, `:371-412` for input clearing, `:164-172` for `authoritative_done` and `:220-230` for footer append. All five citations had moved. | Updated to `:355-362`, `:1387-1433`, `:384-407`, `:163-172` and `:558-575`; added explicit prompt-API, send-keys-fallback and "never assumed to be ash" statements. `:61` was extended to state the ash default and the `--type opencode` opt out. | `:355-362`, `:1660-1695`, `:1387-1433`, `:210-212` |
| `docs/ash-quirk-audit.md` | `:45` (entry 1) and `:100` (U14) keep old citations `:361-370`, `:1622-1631` and `:416-440`; the prose itself already said plain text and no wrapper. | Historical entries left untouched as instructed. Added a "Current state, 5 Dec 2026" note at `:5-14` with current exact lines and the statement that `ash-call-agent` is an internal ash widget, not an orch delivery wrapper. | `:355-362`, `:1660-1695`, `:1387-1433`, `:210-212` |
| `docs/agent-loop.md` cross-references in `docs/confirm.md`, `docs/e2e.md`, `docs/film-iterations.md`, `docs/interactive.md`, `docs/release-beta.md`, `docs/release-v1.md`, `docs/shell.md`, `docs/tinylm.md`, `docs/zsh-fork.md` | None. They describe the in-shell agent loop, opt-in gate and events, not orch delivery or agent-type defaults. | No change. | n/a |
| `ash/ash.zsh`, `ash/smoke-test.sh` | `ash-call-agent` appears as an internal widget and in its smoke test, not as an orchestrator delivery instruction. | No change. | `:362` |
| Repo instruction and skill files | No `AGENTS.md`, `CLAUDE.md`, `SKILL.md`, `.claude/` or `.opencode/` file exists in this worktree. | No change. | n/a |

Corrected docs: `docs/ash-agent-best-practices.md`, `docs/ash-quirk-audit.md`.
New doc: this report. No active doc outside `docs/agent-loop.md` still claims a
wrapper or a blanket ash assumption.

## Verification

Commands and outputs, all run in this worktree:

- `grep -rniI "ash-call-agent" README.md README.ash.md docs/ash-agent-best-practices.md docs/ash-quirk-audit.md config/` returned only the corrected/neutral lines: `docs/ash-agent-best-practices.md:59`, `docs/ash-quirk-audit.md:14`, `:45`, `:53`, `:100`. Lines 45, 53 and 100 are the preserved historical entries; 14 and 59 state that orch adds no wrapper.
- `git diff --check` printed `clean` (empty output, exit 0).
- `git status --short` printed ` M docs/ash-agent-best-practices.md` and ` M docs/ash-quirk-audit.md` before this report was added.
- No code, test or shell file was modified.
