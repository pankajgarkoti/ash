# ash

A shell that knows when to stop being a shell.

> **Status — phase 1 shell layer is observability only.** Stock zsh `preexec`/`precmd` hooks write a redacted JSONL transcript and log the local router's decision. The opt-in agent path adds `ash-ask` (a shim usable from plain SSH) and `ash-run`, which records bounded, redacted command output for the next prompt. **No keystroke capture, no agent routing, no agent execution, and no `?`/`!` handling in the shell hooks.** The agent-facing behaviour described below is the target design, not what ships today. See `docs/shell.md`.
>
# Agent loop v0.2: full execution at L1+, deny-all at L0
`propose:` gets a pure policy gate and an `ash_propose` event with
`allow`/`confirm`/`deny`, a reason and an attempt number. At L1, L2 and L3 both
`allow` and `confirm` execute the exact proposed command immediately, including
state-changing, destructive and outward commands, with no confirmation step.
`deny` blocks execution and L0 stays deny-all. The owner explicitly accepted
this full execution authority and its risk on 1 Dec 2026. `ash-confirm` is no
longer required; it survives as an optional manual replay tool. Neither path is
wired into the default shell hooks yet. See `docs/agent-loop.md` and
`docs/confirm.md`.
>
# Interactive programs are opaque (PR #5, merged)
editors, ssh, REPLs, pagers and `htop` get only `interactive_start`/`interactive_end`
events with program, cwd and timestamps. No screen capture, no byte stream, no
screen parsing. See `docs/interactive.md`.
>
# Unexpected-behaviour e2e harness (branch `tests/e2e-harness`)
replays scripted sessions through the real sink and the agent loop with a fake
provider, offline and deterministic. It counts unexpected events by class and
writes `data/e2e-report.md`. See `docs/e2e.md`.
 output or an agent's reply. The agent sees the current directory and enough state to work with; at L1+ it executes admitted proposals openly, with every execution logged and redacted rather than applied silently to shell state.

The hard part is the router. If it hijacks `git st` once, the whole thing is dead. So the planned design bias is: default to the shell, route to the agent only when the line is unmistakably natural language or explicitly marked with `?`. `!` forces the shell. Low confidence asks, never guesses. Phase 1 logs the decision but does not act on it.

The router is **English-only**. Non-English lines are labelled `out_of_scope`: kept for audit, never trained on, never counted as misses.

## Where it is right now

Still early: no shell patch, no shell-side agent routing. Phase 1 of the shell layer is in place using stock zsh hooks only (no ZLE widget or keybinding overrides); it logs the router decision and a redacted JSONL transcript. **Phase 1 does not route to an agent yet**: every accepted line still runs normally. The standalone agent loop (`src/ash_agent.py`) reads the phase-1 transcript, makes one configurable provider call, and acts on `reply:` and admitted `propose:` output. The pure policy gate in `src/ash_policy.py` uses risk class, intervention level and attempt cap to decide `allow`, `confirm` or `deny`. At L1+ both `allow` and `confirm` execute the exact command immediately with no confirmation; `deny` and L0 run nothing. Every execution gets a redacted `ash_exec` line and an `agent_exec` transcript row with `acted:true`. The router pipeline is now much stronger, and the history of that strength matters.

First I widened the corpus far beyond voice: agent tool calls, opencode user/assistant/tool text, bus traffic, briefs, man pages, public English prose and command datasets. That produced ~344k lines, but it also exposed the real problem — most of it was not user-typed input. Six parallel labellers then went through 3,300 lines and kept only 260 real queries and 172 real commands; 2,482 lines were excluded as assistant prose, logs, stage dialogue and generated text.

Retrained on the 3,300-line gold set plus clean corpora (128k lines, disjoint seed 7):

- Hybrid held-out accuracy **99.66%**.
- False positives: held-out **0.25%**, 2,000-line command probe **0.30%**, 24h simulated stress **0.36%** — all under the 0.5% budget.
- Latency p99: **0.04 ms** classical, about **5 ms** with the tiny head — nowhere near the 50 ms ceiling.
- All six model families clear latency. On this command-heavy eval, char-CNN and TF-IDF SVC also clear standalone FP, but with 89% and 41% false negatives; a mostly-command classifier looks good by construction. The hybrid remains the right choice.
- 46 tests before the merge; the merge commit re-ran the gates and the ONNX artifacts are committed.

Then I fixed the eval. `src/eval_v2.py` built a balanced, session-disjoint set: 2,000 query / 2,567 command, plus a 2,264-command probe. It also exposed how thin the honest query pool is — only 69 held-out real queries, so 1,931 of the 2,000 queries are SQuAD fill. I report both the full balanced numbers and the honest 69-query slice.

On the balanced eval, the picture changed:

- Hybrid FP still holds (**0.08%**, probe **0.22%**), and low-band is perfect on the tiny low-band slice — but query recall collapses: **97.6% FN** overall, **60.9% FN** on the honest slice. The hybrid is effectively a shell with a `?` escape hatch.
- The tiny head alone gets **90.3% query recall** but FP **0.74%** — over the 0.5% budget.
- BERT/ONNX reach **99.6% accuracy** with ~5 ms p99, but FP **0.51–0.55%** — borderline over budget.
- TF-IDF SVC is the only standalone head that clears FP on both eval and probe (0.16%/0.13%), with 16.9% FN.
- The earlier char-CNN "zero FP" was vacuous: with a real query side it predicts query 0% of the time (FN 100%).

So I am **not calling the router finished**. The FP budget is satisfied structurally, but the thing the router is supposed to do — find natural-language queries — is not. The binding failure is now query recall, and the cause is the same as before: not enough honest query labels. The next step is my double-pass over the uncertainty queue and many more real query lines, not a bigger model. All numbers and provenance are in `data/eval-v2-report.md`; `docs/tinylm.md` has the full comparison.

I then benchmarked router + fallback on false negatives, which is the architecture I actually want. Branch `bench/router-fallback` has five variants across four routers (`63f1b41`, no merge to master).

**Result: ship no fallback yet.** The only passing high-recall combination is **TF-IDF SVC router-only**: FP 0.16% / probe 0.13%, recall 0.831 full / 0.609 honest, p99 1.2 ms. Hybrid router-only still passes on FP but its recall is 0.024 — a shell with a `?` escape hatch, not a router.

Every fallback variant misses the FP gate on the measured corpus:

- narrow rescue: about 1.2–2.0% FP — it converts rare/unknown command failures into agent turns;
- any non-zero exit: about 34% FP — 32% of the eval commands are tldr `{{ }}` templates that fail literally;
- any-error with hard guard: about 20% FP;
- any-error with the agent judging side effects: same firing rate as any-error, but with full context (command, exit code, stdout/stderr, cwd, transcript). The judgment load is real but bounded.

The benchmark can't distinguish "tool missing on this machine" from "user meant something else," so I am not relaxing the FP budget on corpus data. Full numbers: `data/router-fallback-report.md` and `docs/router-fallback.md` on the branch. Next move stays the same: better real typing data and my double-pass, not another architecture tweak.

## Try it

```sh
cd ~/Desktop/code/ash
python3 src/ingest.py --inventory                    # read-only history inventory
python3 src/ingest_voice.py                          # rebuild English query corpus
python3 src/ingest_agent_transcripts.py              # rebuild command corpus
python3 src/baseline.py --train data/synthetic_seed.jsonl --eval-split 0.25
python3 src/tinylm.py --benchmark                    # classical vs tiny fallback
python3 src/stress.py --hours 24 --rate 5000         # simulated campaign -> data/stress-report.md
python3 src/bench.py --model models/router-v0.json --n 500
python3 -m unittest discover -s tests -v

# agent loop v0.2: full execution at L1+, deny-all at L0
python3 src/ash_agent.py --session demo --print-prompt   # no provider call
python3 src/ash_agent.py --session demo --level L3 --trigger repair
python3 -m unittest tests.test_ash_agent -v             # fake provider + runner
python3 -m unittest tests.test_ash_confirm -v           # legacy manual replay
python3 src/ash_confirm.py p-0123456789ab --session demo  # optional; needs ASH_AGENT_ENABLED=1

# unexpected-behaviour e2e harness (offline, deterministic):
python3 src/e2e_harness.py                             # -> data/e2e-report.md
python3 src/e2e_harness.py --clean-only                # green check, exits 0
python3 -m unittest tests.test_e2e_harness -v          # 7 classes, fake provider
```

Everything runs on CPU, with no dependencies for the core path. The harness never executes fixture commands; the agent loop itself executes admitted proposals at L1+ and logs each one.

## Intervention levels

Phase 1 still only logs the route and never intervenes. The standalone agent loop's `propose:` gate reads `ASH_LEVEL` (default L1) and applies these rules to proposals. The zsh hooks do not run proposals. The loop is one turn by default; `--turns N` or `ASH_TURNS=N` selects a bounded multi-turn loop (hard maximum 8) that self-stops on `done` or reports `max-turns`. See `docs/agent-loop.md`.

To enable multi-turn in the zsh playground, export the value in the rc that starts the shell, before sourcing the fork's `ash.zsh`:

```sh
export ASH_TURNS=3
export ASH_ASK_TIMEOUT=180
```

Then one ask can drive several steps, for example `? In scratch/note.txt, add a line called SECOND, then add a line called THIRD, then report the line count and stop.` The sink `agent_query` row should show `"turns": 3`, and the transcript should contain `agent_turn_start`, one `agent_turn_end` per turn, and one `agent_done` with the stop reason. If it still shows `"turns": 1`, the variable is not in the bridge process environment.

| Level | Name | Behaviour |
|-------|------|-----------|
| L0 | shell-only | Router off. Every proposal is `deny`; nothing executes. |
| L1 | conservative (default) | Only `?` or unmistakable English NL admits a proposal. `allow` and `confirm` both execute immediately. |
| L2 | balanced | L1 plus syntax/not-found fallback. All admitted decisions execute, including destructive and outward `confirm`. |
| L3 | adventurous | L2 plus semantic repair. Two attempts per exact command; a third repeat is denied. Distinct commands each start at attempt 1. |

`? something` forces the agent. `! something` forces the shell. **Planned, not implemented in phase 1**: today these are passed through literally as ordinary shell text. In the agent loop, an explicit `?` is a `sigil` trigger that admits a proposal. Destructive and outward commands keep the `confirm` decision, but under full execution authority that means they run immediately with no human step. The owner accepted this risk explicitly.

## Layout

```
README.md       this file
PLAN.md         chronology, gates, phases beyond the router
LABELING.md     how to label lines and levels
docs/tinylm.md  tiny-model research and measured comparison
src/            schema, redaction, ingest, router, tiny model, stress harness,
                local router daemon/client + redacted transcript sink,
                ash_agent.py (agent loop + policy gate + autonomous execution),
                ash_policy.py (pure risk class / level / attempt policy),
                ash_shell.py (explicit opt-in agent entry point),
                ash_ni.py (non-interactive command log + bounded output),
                e2e_harness.py (unexpected-behaviour replay harness)
bin/            ash-ask shim, ash-run wrapper and the one-shot installer
zsh/            phase-1 stock zsh preexec/precmd hooks: router confidence +
                structured transcript + non-interactive TRAPDEBUG log
                (no ZLE widget / keybinding changes). Full integration is
                the separate ash-zsh fork, see docs/zsh-fork.md
docs/shell.md   lightweight stock-hook install and verification
docs/zsh-fork.md  full integration: fork commits, build, Ctrl-X a, native
                event schema, smoke test and upstream rebase
docs/agent-loop.md  agent loop, protocol, policy gate and config
docs/e2e.md     unexpected-behaviour taxonomy, fixtures and harness
docs/interactive.md opaque interactive-program sessions
docs/release-v1.md v1 gates, install and rollback
docs/release-beta.md v0.1.0-beta scope, gates, evidence, limits, rollback
data/           redacted corpora, stress report, e2e fixtures + report
models/         versioned router artifacts
tests/          unittest suite
config/         example .zshrc additions
```

## Rules I am holding to

- The router stays local. No typed text leaves the machine through it.
- Shell is the default. False positives are the binding constraint, not raw accuracy.
- Secrets are redacted before anything is written to `data/`.
- The transcript is turn-by-turn; tool calls do not become a permanent log.
- At L1+ the agent executes admitted proposals openly; `deny` and L0 never run anything, and every execution leaves a redacted `acted:true` row. Execution is opt-in through `ASH_AGENT_ENABLED=1`.
- Full zsh integration is a first-class fork at `https://github.com/pankajgarkoti/ash-zsh`, with native C command hooks, an opt-in `ash-ask` builtin and a `Ctrl-X a` ZLE widget. Upstream stays rebaseable through labelled commits. The stock-hook opt-in path remains documented as the lightweight option; see `docs/zsh-fork.md` and `docs/shell.md`.

The router numbers now hold on a session-disjoint eval with real agent inputs (hybrid+CNN, FP 0.36% eval / 0.41% probe, honest recall 69.88%). The stock zsh hooks log router confidence and a redacted JSONL transcript. Full integration is now a first-class zsh fork with native C command hooks, an opt-in `ash-ask` builtin and a `Ctrl-X a` ZLE widget; see `docs/zsh-fork.md`. The scoped, opt-in beta and its evidence are in `docs/release-beta.md`.
