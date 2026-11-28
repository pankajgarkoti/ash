# ash eval-v2 report — balanced, query-rich eval (29 Nov 2026)

Balanced by construction: the old eval held ~46 queries against ~25.5k commands, so a mostly-command classifier cleared FP almost by construction (char-CNN 99.84% / FP 0.0 with FN 89%). This eval is query-rich with honest labels only. No tuning was done to pass; numbers are reported as measured.

## Eval composition (exact counts, label provenance)

- seed=7; train pool = POOL_FILES 80% session-disjoint side (n=128008 pooled, train kept below); eval is carved from the 20% held-out side plus SQuAD fill, so eval sessions/texts never train.
- held-out side: n=21664 (q=69 c=21474, by source: {'public-tldr': 9525, 'agent-claude': 8484, 'system-docs': 426, 'agent-opencode': 383, 'adversarial': 72, 'public-nl2bash': 2584})
- eval honest queries (all held-out, gold-vetoed): 69 -- these are ALL the honest queries the held-out side holds; train keeps the other ~80%.
- opencode_queries new lines: 0 (only the gold opencode-user query lines count; mechanical labels not resurrected)
- public-squad pool: 130174 questions; spot-check 30/30 end with '?'; taken 1931 to reach >=2000 eval queries. SQuAD is web trivia, not shell-adjacent requests -- the honest slice below is the load-bearing query metric.
- command quotas (eval, held-out commands): {'public-tldr': 937, 'agent-claude': 944, 'public-nl2bash': 439, 'system-docs': 42, 'agent-opencode': 133, 'adversarial': 72}; held-out command mix: {'public-tldr': 9525, 'agent-claude': 8484, 'system-docs': 426, 'agent-opencode': 383, 'adversarial': 72, 'public-nl2bash': 2584}
- command probe quotas: {'public-tldr': 887, 'agent-claude': 836, 'public-nl2bash': 441, 'system-docs': 50, 'agent-opencode': 50, 'adversarial': 0}
- gold veto texts (never train/score): 2866
- eval_n=4567 (q=2000 c=2567); probe_n=2264; train_n=102209 (c=101539 q=670)
- low-band (classical conf<0.95): n=56
- English-only: non-latin-script lines dropped from the held-out side before write (3915 lines, out_of_scope, never score); train keeps v1-pool composition incl. 17240 non-latin command lines (tldr CJK examples, Hindi TTS) for apples-to-apples comparison. `out_of_scope`/`excluded`/`mixed` never train or score.
- Disjointness: eval and probe take whole (source, session) groups first; train excludes every eval/probe session and text.

## Gate 1 -- hybrid / classical / tiny on the balanced eval

| head | acc | cmd P/R | query P/R | FP (cmd->q) | FN (q->cmd) |
|---|---|---|---|---|---|
| classical | 0.5704 | 0.567/0.9977 | 0.88/0.022 | 6 (0.0023) | 1956 (0.978) |
| tiny | 0.9531 | 0.9289/0.9926 | 0.9896/0.9025 | 19 (0.0074) | 195 (0.0975) |
| hybrid | 0.5721 | 0.5679/0.9992 | 0.96/0.024 | 2 (0.0008) | 1952 (0.976) |

## Gate 1b -- honest slice (eval lines that are NOT SQuAD fill)

- honest slice n=2636 (queries=69)
- hybrid: acc=0.9833 cmd P/R=0.9839/0.9992 query P/R=0.931/0.3913 FP=2 (0.0008) FN=42 (0.6087)
- tiny: acc=0.9898 cmd P/R=0.9969/0.9926 query P/R=0.7625/0.8841 FP=19 (0.0074) FN=8 (0.1159)

## Gate 2 -- low-band accuracy (the slice the tiny head owns)


- classical: acc=0.8571 n=56 fp=4 fn=4
- tiny: acc=0.9286 n=56 fp=0 fn=4
- hybrid: acc=1.0 n=56 fp=0 fn=0

## Gate 3 -- calibration (hybrid, on balanced eval)

- low<0.6: n=0 acc=None
- mid0.6-0.8: n=0 acc=None
- high0.8-0.95: n=35 acc=1.0
- vhigh>=0.95: n=4532 acc=0.5688

## Gate 4 -- latency p50/p99 (ms/line, batch=1, this machine)

- classical: p50=0.004 p99=0.063 max=0.162 -> PASS (p99 < 50 ms)
- tiny: p50=0.195 p99=5.461 max=13.171 -> PASS (p99 < 50 ms)
- hybrid: p50=0.004 p99=0.072 max=0.289 -> PASS (p99 < 50 ms)

## Gate 5 -- command probe FP (2000 held-out commands, sessions disjoint from train AND eval)

- classical: fp=12/2264 (0.0053) -> MISS (FP budget < 0.5%)
- tiny: fp=35/2264 (0.0155) -> MISS (FP budget < 0.5%)
- hybrid: fp=5/2264 (0.0022) -> PASS (FP budget < 0.5%)

## Gate 6 -- stress stream (simulated 120000 lines over the v2 eval side)

- classical: acc=0.5704 fp=157 (0.0023) fn=51401 (0.978) -> PASS
- hybrid: acc=0.5721 fp=52 (0.0008) fn=51295 (0.976) -> PASS

## Gate 7 -- bake-off on the balanced split (same train/eval/probe, seed 7)

| model | eval acc | eval FP | eval FN | low acc | probe FP | p50 | p99 |
|---|---|---|---|---|---|---|---|
| hashLR | 0.9531 | 0.0074 | 0.0975 | 0.9286 | 0.0155 | 0.194 | 5.533 |
| skl_lr | 0.9488 | 0.0035 | 0.1125 | 0.9107 | 0.0062 | 0.696 | 1.281 |
| skl_svc | 0.9251 | 0.0016 | 0.169 | 0.875 | 0.0013 | 0.639 | 1.199 |
| cnn | 0.5621 | 0.0 | 1.0 | 0.2321 | 0.0 | 0.271 | 0.365 |
| bert | 0.9963 | 0.0051 | 0.002 | 1.0 | 0.0075 | 2.267 | 5.297 |
| onnx8 | 0.9961 | 0.0055 | 0.002 | 1.0 | 0.008 | 0.857 | 4.482 |

## Reading: does the earlier "zero FP" survive a real query side?

- hybrid on balanced eval: acc=0.5721 FP=0.0008 FN=0.976.
- char-CNN standalone: acc=0.5621 FP=0.0 FN=1.0 -- the v1 'zero FP' does NOT survive honestly: the head never predicts query at all (FN ~100%), so FP=0 is vacuous, not learned separation.
- TF-IDF SVC standalone: acc=0.9251 FP=0.0016 FN=0.169.
- Verdict: the v1 FP zeros were measured against a 46-query eval side. Standalone heads must clear FP < 0.5% HERE, with query recall reported alongside, before any ship claim. The hybrid gate (rules never overridden) remains the only shippable shape; the honest (non-SQuAD) slice is the load-bearing query metric.

## Caveats (load-bearing)

- Labels are agent-curated (gold shards), not human ground truth; the gold uncertainty queue is unresolved.
- Most of the query side is SQuAD trivia questions, not shell-adjacent requests: they teach question-shape, not router intent. Query recall here overstates real short-request recall.
- Train side stays command-heavy (clean command corpora dwarf honest queries); balanced SGD compensates, reported honestly.
- No paid spend, no GPU, no model call per eval line, no merges beyond this brief's scope.

