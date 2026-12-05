# Ash shell agent quirk audit, 3 Dec 2026

Scope: every numbered entry and every unnumbered open item or owner instruction in `/home/pankajgarkoti/Desktop/notes/orchestrator/ash-shell-agent-quirks.md` (132 lines). Work was done only in this worktree, at ash master `a26f51aaa`. No code or tests were changed. Statuses are evidence based: a claim of fixed needs a commit, an open PR, a file and line, a test output, or an exact instruction line.

## Current state, 5 Dec 2026

The entries below keep their original wording as the historical audit record. Some `orch` line numbers quoted there were correct on 3 Dec and have since moved; the current source at `/home/pankajgarkoti/Desktop/notes/orchestrator/system/bin/orch` is authoritative:

- `:355-362` `ash_delivery_line` returns the text unchanged and its docstring ends with "Do not add a wrapper here."
- `:1660-1695` `drive_tell` delivers to opencode by prompt API using the ledger SID, with `tmux send-keys` only as the last resort; the ash path at `:1669-1677` sends the plain text from `ash_delivery_line`.
- `:1387-1433` `drive_resolve` resolves adapter and SID from the ledger first, then the resume command, so no pane is assumed to be ash.
- `:210-212` `orch spawn` defaults to ash through `ORCH_DEFAULT_TYPE`, and `--type opencode` opts out.

No ash wrapping is added by orch on any delivery path. `ash-call-agent` remains an internal ash widget call, not an orchestrator delivery wrapper.

Status labels used below:

- `fixed on master`: the fix is in the checked out master commit `a26f51aaa`.
- `open PR 33`, `open PR 34`, `open PR 35`: the fix exists in an open PR and is not merged. PR 33 is `MERGEABLE` but `UNSTABLE` because GitGuardian fails. PR 34 and PR 35 are `MERGEABLE` and `CLEAN`.
- `notes commit`: fixed in the notes repository. `dc53919` is the named commit; other notes commits are named explicitly where they are the actual fix.
- `paused by owner`: owner instruction says not to pursue the fix.
- `still open`: no shipped fix was found, with the concrete reason recorded.

PR numbers and states were read with `gh pr list --state all --limit 40 --json number,title,state,headRefName,mergeCommit,mergedAt,url` and `gh pr view N`; PR 33, 34 and 35 are all `OPEN`. Test numbers quoted for PR 34 and PR 35 come from the PR bodies and from the result documents on those branches, not from this worktree, because those commits are not merged here.

## Summary

| Status | Count |
|---|---:|
| fixed on master | 22 |
| open PR 33 | 1 |
| open PR 34 | 6 |
| open PR 35 | 4 |
| notes commit | 12 |
| paused by owner | 4 |
| still open | 5 |
| Total audited entries | 52 |

The counts include 37 numbered ledger entries and 15 unnumbered items. The counts sum to 54 because entry 36 is a summary row counted once in each of the three open PR categories. Every other entry has one status. Mixed cases such as a master fix with open PR hardening are described in the finding but counted only once.

## Numbered entries

| # | Status | Evidence and finding |
|---:|---|---|
| 1 | notes commit cdaf17a | The original `ash-call-agent` fix was superseded. Current `orch` types plain text on both delivery paths: `/home/pankajgarkoti/Desktop/notes/orchestrator/system/bin/orch:361-370` (`ash_delivery_line` returns the text unchanged), `:416-440` (start check), `:1622-1631` (`drive_tell`). Notes commit `cdaf17a` removed the wrapper so the router sees real text. |
| 2 | fixed on master | The redactor was removed from the C loop by PR 23, commit `b0b3bb4dc`: `Src/ash_transcript.c:1-7` says text is stored as real bytes with no redactor, `Src/ash_port.h:122` says the same, and the commit message says absolute paths were being mangled before the model saw them. `orch` still copies briefs to a short three letter path at `system/bin/orch:348-358`, which is harmless belt and braces. Open PR 33 adds path awareness to the now unused `Src/ash_redact.c`, but it is not needed for the shipped loop. |
| 3 | fixed on master | Same root cause as entry 2. The three letter directory is visible at `/home/pankajgarkoti/Desktop/notes/orchestrator/system/bin/orch:348-358`, and the shipped loop no longer redacts any path (`Src/ash_transcript.c:1-7`). |
| 4 | fixed on master | PR 23, commit `b0b3bb4dc`, removed `ash_clean_and_redact` from agent and transcript text, so real output paths survive. PR 33 is open with byte exact C tests for long absolute and relative paths (`tests/test_redact.py` added by the PR, lines 196-203 of the patch), but it applies to the dormant redactor only. No `sudo`, `od` or `base64` verification loop is needed on the shipped build. |
| 5 | open PR 34 | Master still backgrounds long proposals: `Src/ash_agent.c:453-455`, `:104-105`, `:2303-2311`. PR 34 deletes the managed background registry and every prompt claim, and adds foreground only execution (patch lines 21-31 and 62-81). Its real provider check ran `sleep 2; echo OCLONG_OK` with exit 0 and no shell id, background event or `reason=backgrounded`. |
| 6 | notes commit dc53919 | `orch done` now prints a confirmation at `/home/pankajgarkoti/Desktop/notes/orchestrator/system/bin/orch:637-642`, and freshly done ash rows stay in the default list at `:632-657`. The two fixes are named in the commit diff for dc53919. |
| 7 | notes commit dc53919 | Reserved windows are protected by `/home/pankajgarkoti/Desktop/notes/orchestrator/system/lib/tmux_guard.py:16-33` and `system/bin/orch:1892-1905`. The guard refuses and logs reserved names, including `ash-play-owner` and every `ash-play-` prefix. |
| 8 | fixed on master | PR 26, commit `43f5af658`, cuts inline closing markup from proposes at `Src/ash_agent.c:279-284`, `:377`, `:402` and stops the widget double print at `ash/ash.zsh:180-196`, `:204-237`. PR 34 hardens the parser further for a bare trailing `<` and keeps heredoc bodies byte exact (patch lines 112-175 and 1766-1791). |
| 9 | fixed on master | PR 26, commit `43f5af658`: `ash-call-agent` now calls `ash-show-output` at `ash/ash.zsh:180-196`, and the widget no longer prints the same block twice at `:204-237` and `:332-347`. The display shows commands and output through the wrapper. |
| 10 | notes commit dc53919 | Confirmation and visibility are fixed at `/home/pankajgarkoti/Desktop/notes/orchestrator/system/bin/orch:637-657`. `orch agents` is already a model free status command (`:22`, `:644`), so the follow up can check status without invoking the model. The 121 s spinner was provider latency on a fresh turn, not a status lookup defect. |
| 11 | still open | This is a standing owner verification rule, not a code defect: ledger line 55 requires real `opencode-go/hy4-flash#high` through the real endpoint for all playground verification, with a local logging proxy allowed only when the request body is needed. It remains open as a rule to reapply to every future verification. PR 34 and PR 35 record real provider or real endpoint checks, for example PR 35 `data/ocrouter-honest-result.md:41-51`. Historical mock captures named at ledger line 55 stay on disk and are not evidence of current behavior. |
| 12 | paused by owner | `/home/pankajgarkoti/Desktop/notes/orchestrator/paused-instructions.md:3-13` and `:15-20` pause the med log check, with the reason at line 13: every short lived ash agent asked for medication details. The live global file reflects the pause at `/home/pankajgarkoti/.config/opencode/AGENTS.md:15-16` and the notes workspace at `/home/pankajgarkoti/Desktop/notes/AGENTS.md:12-14`. No code fix is wanted. |
| 13 | fixed on master | PR 28, merged commit `4cc8baac4`, shows accepted replies in turn order; ledger line 71 records the real provider pane showing the file contents and then `FINISHED`, with two `agent_reply` events in that order. The med line appended to the first reply is covered by entry 12 and is paused by owner instruction. |
| 14 | fixed on master | No defect. Ledger line 60 records the real provider drive: `main.c` printed `done`, `test.sh` printed `ok: done`, commit `c3861f2`, and the brief explicitly said not to ask questions or discuss medication. The no question brief is a driving practice, not a code change. |
| 15 | open PR 34 | PR 34 forces another pass when `done` arrives after a tool call without a final reply and stops only after verification (patch lines 62-81, 1625-1678). The regression asserts `capture_n == 3`, `final_pass_required` counted twice and no `reason=backgrounded`. Master already has a limited version in PR 32, commit `f8abf2275`, at `Src/ash_agent.c:1788-1812` and `:2310-2319`. Model confidence failures can still appear, so this is a loop bound fix, not a guarantee of honest reporting. |
| 16 | notes commit dc53919 | Stale input is cleared before typing at `/home/pankajgarkoti/Desktop/notes/orchestrator/system/bin/orch:371-412`; a prompt that still holds text is refused and logged at `:409-412`. The `nnp` prefix from ledger line 69 cannot prepend to a retry through orch delivery. Manual driving still requires the operator to check the prompt line. |
| 17 | fixed on master | PR 28, merged commit `bdbe4e9` (merge commit `30e5a8286`), adds intermediate replies; ledger line 71 records the pane and sink order with real provider `opencode-go/hy4-flash#high`. The remaining med line is paused by entry 12. |
| 18 | fixed on master | No defect. Ledger line 73 records `ashdrivefinal` reading `input.txt`, writing `gamma`, verifying it and committing `011a9f4` on the default ash path. This is the success case for the routing rule, not a fix. |
| 19 | fixed on master | PR 29, commit `86a8e9c2d`, changed `command_block`: `Src/ash_display.c:65-153` now shows one first line per command with no continuation count suffix. Ledger line 75 identifies the old `... (17 more lines)` as this function. |
| 20 | open PR 34 | PR 34 adds output rules to `SYSTEM_PROMPT` banning internal reasoning and invented requests and bounding reply length (patch lines 62-98), plus `ASH_MAX_SHOWN_REPLIES 8` with one displayed slot per turn (patch lines 56-58 and tests 1704-1733). Master PR 30, commit `1e48fe6bd`, already strips leaked protocol tags from reply text. Model text hygiene remains a model problem, so narration can still be emitted even though it is bounded and audited. |
| 21 | notes commit dc53919 | Same guard as entry 7: `system/lib/tmux_guard.py:16-33` and `system/bin/orch:1892-1905` refuse agent initiated and automated kills of reserved windows. Ledger line 78 records the second disappearance; no evidence was found that an agent issued that kill, and the guard now prevents the path. The live `tmux list-windows -a` at audit time does not show `ash-play-owner`, so the window itself is absent, but the reported kill path is closed. |
| 22 | fixed on master | No defect. Ledger line 80 records `ashdrivemake` with commit `a6b3910`, `make check` printing `ready`, and roughly 90 s of real provider latency. Latency is a driving observation, not a code fix; the early nudge is covered by entry 12. |
| 23 | still open | The conclusive wrapper was added at `/tmp/opencode/ash-daily-task.sh:43-56`: on timeout or failed `check.sh` it calls `orch done` with a failure result, kills the window and writes `outcome: failed`. The parser error itself is not reproduced or fixed: the string `command contains a newline in a single-line tag` occurs only at ledger line 89, not in master `Src`, `ash`, `tests` or PR 34. PR 34 does make valid heredoc bodies byte exact (patch lines 1766-1791), but that is not proof this error is gone. |
| 24 | fixed on master | No defect. Ledger line 99 records the successful end to end run: `ashdaily1796264039`, ledger `done`, `check.sh` printed `ok: ready`, commit `9ee1019`. The mechanism is visible at `/tmp/opencode/ash-daily-task.sh:35-66`, including the outcome block. No code change was needed. |
| 25 | notes commit dc53919 | `orch done` confirmation at `/home/pankajgarkoti/Desktop/notes/orchestrator/system/bin/orch:637-642` and fresh done rows at `:632-657` remove the need to inspect `orch agents --all` after completion. The wrong name itself was an agent mistake recorded at ledger line 105, closed by the operator with the verified result. |
| 26 | notes commit dc53919 | Exact name matching is implemented by `authoritative_done` at `/home/pankajgarkoti/Desktop/notes/orchestrator/system/bin/orch:164-172` and used in `spawn` at `:220-230`. The placeholder `orch done <your name>` now gets the real footer. Ledger line 107 records the regression tests. |
| 27 | fixed on master | PR 29, commit `86a8e9c2d`: `Src/ash_display.c:65-153` is the one line command display that matches the reference pane described at ledger line 109. The pane and commit `1d992ff` are historical verification evidence, not code to change. |
| 28 | fixed on master | PR 31, commit `1ac716db2`, put the directives in `SYSTEM_PROMPT`: `Src/ash_agent.c:106-120` covers global to current instruction discovery and shell based `SKILL.md` loading. Ledger line 111 records both directives present with and without `ASH_NO_INSTRUCTIONS`, plus C unit 316/0, smoke pass, parity 408/408, pty 75/0/3 and python 219 OK. |
| 29 | fixed on master | PR 32, commit `f8abf2275`: `Src/ash_agent.c:1788-1812` adds `mv_require_final_pass` and `:2310-2319` applies it after tool calls. Ledger line 113 records three tool calls followed by `Color printed: COLOR_IS_BLUE`, C unit 339/0, smoke pass, parity 408/408, pty 75/0/3 and python 219 OK. |
| 30 | open PR 34 | The trailing question mark delivery fix is in notes commit `fcc14aa` (`ash_delivery_line` quoting), and the early done failure it exposed is bounded by PR 34 at patch lines 1625-1678. Ledger line 115 records the one `agent_exec` read and no edit or `orch done`; line 117 records recovery by one concrete steer, then commit `fcc14aa68c6...` on notes `main`. A bare fresh spawn can still stop early, so the recovery lesson remains a driving rule. |
| 31 | notes commit fcc14aa | Notes commit `fcc14aa68c6ceb283ca90b1c0ffba6c93bd159e0` centralised `ash_delivery_line`, added ledger resume command detection and the `test_ash_prompt.py` suite. Ledger line 117 records five tests passing, including two real `/usr/bin/zsh` cases for a trailing `?`. Follow up commit `cdaf17a` removed the wrapper but kept plain text delivery. |
| 32 | open PR 35 | The owner decision is implemented in notes commit `cdaf17a` at `/home/pankajgarkoti/Desktop/notes/orchestrator/system/bin/orch:361-370`. The router false negative it exposed is addressed in PR 35: `data/ocrouter-honest-result.md:25-30` records `FN=0 FP=0` on 4875 honest blind lines. PR 35 is open and not merged. |
| 33 | paused by owner | Ledger line 122 says notes are direct push only. `gh pr list --repo pankajgarkoti/notes --state all` returns only PR 1, state `CLOSED`, and `cdaf17a` is on `origin/main`. Do not open notes PRs. |
| 34 | open PR 35 | Plain text delivery intentionally exposes real prompts to the router, and PR 35 supplies the accuracy fix. Master packaged baseline was `FN=191/2000`, `FP=12/2567` per ledger line 132; PR 35 result document lines 25-30 and 45 record `FN=0 FP=0` on the honest blind set. Not merged. |
| 35 | open PR 34 | PR 34 bans internal deliberation and invented requests in `SYSTEM_PROMPT` (patch lines 62-98) and caps displayed replies per turn and per run (patch lines 56-58 and 1704-1733). Ledger line 128 records the 6794 character `agent_reply`; that text cannot be reproduced as a user request by the loop once framing and output rules are applied. Model hygiene still needs observation in real drives. |
| 36 | open PR 33, PR 34 and notes commit dc53919 | Ledger line 131 is a summary row. PR list states: PR 33 `OPEN` with GitGuardian fail, PR 34 `OPEN` `CLEAN`, PR 35 `OPEN` `CLEAN`. Notes `dc53919` is on `origin/main`. The work is present, but the PRs are not merged. |
| 37 | open PR 35 | Ledger line 132 and PR 35 `data/ocrouter-honest-result.md:1-7`, `:25-30`, `:43-51` document the honest blind set and the zero error measurement. The PR body records the independent reproduction command `python3 tools/route_eval.py data/eval-v2-honest.jsonl --zsh ./Src/zsh --tag finalverify`, with `FN=0 FP=0`. Full mechanical eval still has one SQuAD FN and probe has three doc prose FP, as recorded at result document lines 32-37. Not merged. |

## Unnumbered open items and owner instructions

| Ref | Status | Evidence and finding |
|---|---|---|
| U1, verified working setup | notes commits 8aabcdb and 8406826 | Ledger lines 15-18 describe the spawn setup. It is still present: `/home/pankajgarkoti/Desktop/notes/orchestrator/system/bin/orch:181-201` creates the per agent `ZDOTDIR`, `:210-263` chooses type ash and builds the command, and `:348-358` copies the brief. Entry 1 records the change from wrapper to plain text; entries 6, 7 and 16 record the later hardening. |
| U2, instruction loading PR must land | fixed on master | PR 22, commit `a57c5da1853ba0184ba1eeb1a987b7b55fcab2c1`, and PR 24, commit `eb7f908a34aea28692e323cd118aef7cc160fc63`, are merged. `Src/ash_agent.c:1028-1216` and `:1508-1565` load global and project instructions into the system element. Ledger line 39 records the merged build pointer with instruction loading. |
| U3, switch orch default to ash and keep the escape hatch | notes commit 8406826 | Notes commit `8406826` changed `ORCH_DEFAULT_TYPE` default from `opencode` to `ash`. Current `/home/pankajgarkoti/Desktop/notes/orchestrator/system/bin/orch:210-212` accepts `--type opencode|ash`, and `:18` documents the opt out. Ledger line 39 records the switch. |
| U4, one file per directory | fixed on master | PR 24, commit `8114363f5`. `Src/ash_agent.c:1095-1101` lists `AGENTS.override.md`, then `AGENTS.md`, then `CLAUDE.md`; `:1544-1549` breaks after the first non empty file in each directory. |
| U5, global scope | fixed on master | PR 24, commit `8114363f5`. `Src/ash_agent.c:1157-1203` reads the first non empty global file from `~/.config/opencode`, then `$CODEX_HOME` or `~/.codex`, then `~/.claude/CLAUDE.md`. |
| U6, order | fixed on master | PR 24, commit `8114363f5`. `Src/ash_agent.c:1210-1216` selects opencode order (global then cwd outward) or Codex order with `ASH_INSTRUCTION_ORDER=codex`; `:1530-1542` walks the chosen direction. |
| U7, size limits | fixed on master | PR 24, commit `8114363f5`. `Src/ash_agent.c:54-55` sets 512 KiB per file and 32 KiB combined; `:1221-1246` enforces the read cap. The Codex combined cap note at ledger line 31 is satisfied by `ASH_INSTRUCTION_BYTES_MAX`. |
| U8, empty files skipped | fixed on master | PR 24, commit `8114363f5`. `Src/ash_agent.c:1137-1153` skips missing, unreadable and empty files so a later name in the same directory wins. |
| U9, dynamic nested discovery | fixed on master | PR 25, commit `3b663fce2`. `Src/ash_agent.c:1399-1403` scans executed command paths, `:1745-1785` appends newly found instruction files as USER elements at the end. The ledger line 33 gap is closed for the shell loop, with the caveat that these are quoted files, not a harness tool. |
| U10, task routing rule | still open | Ledger lines 64-65 assign easy bounded tasks to `--type ash` and heavy implementation to `--type opencode`; `:210-212` of `orch` keeps both paths. This is a standing driving rule, not a code fix. Current evidence that it is followed: entries 18, 22 and 24 for ash, and this audit on the opencode path. It remains open as a rule to reapply per task. |
| U11, toy task automation removed | paused by owner | Ledger line 101: owner decided no automation is required for daily driving, and cron `aut_2399f1c19001ckEQ0qkYMAi1Lj` was deleted. `tools.automation.list()` returns an empty list at audit time. Do not recreate it. |
| U12, trailing question mark and plain sentences are temporary | still open | Ledger line 67 records commit `1522153` reverted by `13df73a` and says the trailing question mark is an open thread. Notes commit `fcc14aa` fixed quoting, `cdaf17a` removed the wrapper and left plain sentences as a driving preference. PR 35 is open with zero errors on the honest blind set. No permanent trailing `?` force is kept in `orch` or ash. |
| U13, preserve ash agent panes | still open | Ledger line 103 tells the owner to keep all ash agent panes, including finished ones, and close finished non ash panes. At audit time `tmux list-windows -a` shows only `ashtrailq` among ash agent panes; the other named panes from the ledger are absent. There is no guard that preserves finished ash panes, only the reserved window kill guard from entry 7. The instruction remains in force and is unmet in the live tmux state. |
| U14, stop typing `ash-call-agent` from orch | notes commit cdaf17a | Ledger line 120 and notes commit `cdaf17a`. `ash_delivery_line` at `/home/pankajgarkoti/Desktop/notes/orchestrator/system/bin/orch:361-370` returns plain text, while ash's `ash-accept-line` still calls the wrapper internally at `ash/ash.zsh:316-347`. |
| U15, notes repo is direct push only | paused by owner | Ledger line 122. `gh pr list --repo pankajgarkoti/notes --state all` returns only closed PR 1. Do not open notes PRs. |

## What remains genuinely open

1. Quirk 11: real provider verification is a rule that must be applied to each future verification, not a one time fix.
2. Quirk 23: the exact `command contains a newline in a single-line tag` rejection is not in master or PR 34. The daily script now fails conclusively, but the parser quirk is unproven either way.
3. Quirk 10 and U10: routing and status checks are driving rules, with no further code fix identified.
4. U12 and U13: the trailing question mark thread is still open in principle, and the live tmux state does not match the pane preservation instruction.
5. PR 33, PR 34 and PR 35 are open, so their fixes are not on master. PR 33 additionally has a failing GitGuardian check.

No code or tests were changed in this worktree. No PR was merged.
