# ash eval-v2 report — balanced, query-rich eval (29 Nov 2026)

Balanced by construction: the old eval held ~46 queries against ~25.5k commands, so a mostly-command classifier cleared FP almost by construction (char-CNN 99.84% / FP 0.0 with FN 89%). This eval is query-rich with honest labels only. No tuning was done to pass; numbers are reported as measured.

## Eval composition (exact counts, label provenance)

- seed=7; train pool = POOL_FILES 80% session-disjoint side (n=128411 pooled, train kept below); eval is carved from the 20% held-out side plus SQuAD fill, so eval sessions/texts never train.
- held-out side: n=21765 (q=69 c=21575, by source: {'public-tldr': 9254, 'agent-claude': 8483, 'system-docs': 424, 'agent-opencode': 346, 'adversarial': 72, 'public-nl2bash': 2996})
- eval honest queries (all held-out, gold-vetoed): 69 -- these are ALL the honest queries the held-out side holds; train keeps the other ~80%.
- opencode_queries new lines: 0 (only the gold opencode-user query lines count; mechanical labels not resurrected)
- public-squad pool: 130174 questions; spot-check 30/30 end with '?'; taken 1931 to reach >=2000 eval queries. SQuAD is web trivia, not shell-adjacent requests -- the honest slice below is the load-bearing query metric.
- command quotas (eval, held-out commands): {'public-tldr': 906, 'agent-claude': 922, 'public-nl2bash': 452, 'system-docs': 45, 'agent-opencode': 133, 'adversarial': 72}; held-out command mix: {'public-tldr': 9254, 'agent-claude': 8483, 'system-docs': 424, 'agent-opencode': 346, 'adversarial': 72, 'public-nl2bash': 2996}
- command probe quotas: {'public-tldr': 857, 'agent-claude': 802, 'public-nl2bash': 445, 'system-docs': 40, 'agent-opencode': 44, 'adversarial': 0}
- gold veto texts (never train/score): 2866
- eval_n=4530 (q=2000 c=2530); probe_n=2188; train_n=102222 (c=101543 q=679)
- low-band (classical conf<0.95): n=51
- English-only: non-latin-script lines dropped from the held-out side before write (3811 lines, out_of_scope, never score); train keeps v1-pool composition incl. 17345 non-latin command lines (tldr CJK examples, Hindi TTS) for apples-to-apples comparison. `out_of_scope`/`excluded`/`mixed` never train or score.
- Disjointness: eval and probe take whole (source, session) groups first; train excludes every eval/probe session and text.

## Gate 1 -- hybrid / classical / tiny on the balanced eval

| head | acc | cmd P/R | query P/R | FP (cmd->q) | FN (q->cmd) |
|---|---|---|---|---|---|
| classical | 0.5669 | 0.5634/0.9976 | 0.88/0.022 | 6 (0.0024) | 1956 (0.978) |
| tiny | 0.9519 | 0.9244/0.9953 | 0.9934/0.897 | 12 (0.0047) | 206 (0.103) |
| hybrid | 0.5684 | 0.5642/0.9988 | 0.9412/0.024 | 3 (0.0012) | 1952 (0.976) |

## Gate 1b -- honest slice (eval lines that are NOT SQuAD fill)

- honest slice n=2599 (queries=69)
- hybrid: acc=0.9827 cmd P/R=0.9837/0.9988 query P/R=0.9/0.3913 FP=3 (0.0012) FN=42 (0.6087)
- tiny: acc=0.9908 cmd P/R=0.9953/0.9953 query P/R=0.8261/0.8261 FP=12 (0.0047) FN=12 (0.1739)

## Gate 2 -- low-band accuracy (the slice the tiny head owns)


- classical: acc=0.8627 n=51 fp=3 fn=4
- tiny: acc=0.902 n=51 fp=0 fn=5
- hybrid: acc=1.0 n=51 fp=0 fn=0

## Gate 3 -- calibration (hybrid, on balanced eval)

- low<0.6: n=0 acc=None
- mid0.6-0.8: n=0 acc=None
- high0.8-0.95: n=35 acc=1.0
- vhigh>=0.95: n=4495 acc=0.5651

## Gate 4 -- latency p50/p99 (ms/line, batch=1, this machine)

- classical: p50=0.005 p99=0.067 max=0.189 -> PASS (p99 < 50 ms)
- tiny: p50=0.274 p99=6.613 max=23.137 -> PASS (p99 < 50 ms)
- hybrid: p50=0.005 p99=0.087 max=0.375 -> PASS (p99 < 50 ms)

## Gate 5 -- command probe FP (2000 held-out commands, sessions disjoint from train AND eval)

- classical: fp=5/2188 (0.0023) -> PASS (FP budget < 0.5%)
- tiny: fp=9/2188 (0.0041) -> PASS (FP budget < 0.5%)
- hybrid: fp=1/2188 (0.0005) -> PASS (FP budget < 0.5%)

## Gate 6 -- stress stream (simulated 120000 lines over the v2 eval side)

- classical: acc=0.5667 fp=159 (0.0024) fn=51831 (0.978) -> PASS
- hybrid: acc=0.5683 fp=80 (0.0012) fn=51725 (0.976) -> PASS

## Gate 7 -- bake-off on the balanced split (same train/eval/probe, seed 7)

| model | eval acc | eval FP | eval FN | low acc | probe FP | p50 | p99 |
|---|---|---|---|---|---|---|---|
| hashLR | 0.9519 | 0.0047 | 0.103 | 0.902 | 0.0041 | 0.283 | 6.9 |
| skl_lr | 0.9501 | 0.0028 | 0.1095 | 0.8824 | 0.0032 | 1.021 | 1.747 |
| skl_svc | 0.923 | 0.0016 | 0.1725 | 0.8627 | 0.0018 | 0.953 | 1.728 |
| cnn | 0.5585 | 0.0 | 1.0 | 0.1765 | 0.0 | 0.366 | 0.665 |
| bert | 0.996 | 0.0047 | 0.003 | 0.9804 | 0.0018 | 2.884 | 6.442 |
| onnx8 | 0.9962 | 0.0047 | 0.0025 | 0.9804 | 0.0023 | 1.766 | 12.704 |

## Reading: does the earlier "zero FP" survive a real query side?

- hybrid on balanced eval: acc=0.5684 FP=0.0012 FN=0.976.
- char-CNN standalone: acc=0.5585 FP=0.0 FN=1.0 -- the v1 'zero FP' does NOT survive honestly: the head never predicts query at all (FN ~100%), so FP=0 is vacuous, not learned separation.
- TF-IDF SVC standalone: acc=0.923 FP=0.0016 FN=0.1725.
- Verdict: the v1 FP zeros were measured against a 46-query eval side. Standalone heads must clear FP < 0.5% HERE, with query recall reported alongside, before any ship claim. The hybrid gate (rules never overridden) remains the only shippable shape; the honest (non-SQuAD) slice is the load-bearing query metric.

## Caveats (load-bearing)

- Labels are agent-curated (gold shards), not human ground truth; the gold uncertainty queue is unresolved.
- Most of the query side is SQuAD trivia questions, not shell-adjacent requests: they teach question-shape, not router intent. Query recall here overstates real short-request recall.
- Train side stays command-heavy (clean command corpora dwarf honest queries); balanced SGD compensates, reported honestly.
- No paid spend, no GPU, no model call per eval line, no merges beyond this brief's scope.

