# Owner-prompt eval — 29 Nov 2026 (SUPERSEDED by owner-retrain-report.md)

This eval force-added all owner lines to the query side; the scrub then removed those
sessions from train. The corrected session-disjoint split and retrain are in
`data/owner-retrain-report.md`.

Ground-truth change: every line from `session_message WHERE type='user'` in the local
`opencode.db` is a `query` **by definition**, even when it looks like a shell command.
The old corpus relabeled those lines by shape and then retired them; this run labels by
SOURCE instead (`src/mine_opencode_prompts.py` → `data/opencode-user-prompts.jsonl`).

## Composition

- eval: 4,530 lines (2,000 query / 2,530 command), probe 2,188, train 102,020.
- honest query side: **1,798 lines** (was 69 in the ruled-label eval).
- Non-Latin lines stay `out_of_scope` (4) and never score.
- Session-disjoint split retained; all text redacted before write.

## Gates (completed; report rendering failed on a missing stress key, fixed after)

| gate | eval acc | eval FP | eval FN | probe FP |
|---|---:|---:|---:|---:|
| classical | 0.6241 | 0.0024 | 0.8485 | 0.0014 |
| tiny | 0.8413 | 0.0043 | 0.3540 | 0.0041 |
| hybrid | 0.6347 | 0.0012 | 0.8260 | 0.0000 |

- Hybrid honest FN: **0.807** over 1,798 lines → recall ≈ 0.193.
- Tiny honest FN: **0.3843** → recall ≈ 0.616.
- Hybrid probe FP improved to 0.0; all FP rates still inside the 0.5% budget.

## What this means

The previous "0.3913 honest recall" was measured on 69 easy, hand-collected lines.
With the actual agent-input distribution, hybrid recall collapses to ~0.19 and the
tiny head to ~0.62. This is not a regression — it is a **better ground truth** exposing
the real gap. The router still over-trusts shell shape; owner prompts that contain
commands or code are being sent to the shell instead of the agent.

Next lever: retrain on `data/opencode-user-prompts.jsonl` included in the pool (the
script already prepends it to `POOL_FILES`), then re-gate. No model retraining was done
in this run — gates only.
