# Ruled-labels eval summary (29 Nov 2026)

Eval of the 120 ruled gold-label conflicts: `data/eval-v2-ruled-report.md`
(seed 7), baseline `data/eval-v2-report.md` (seed 7). No tuning, honest numbers.

## Composition

- Ruled: pool 128411; held-out 21765 (q=69, c=21575); eval 4530
  (q=2000, c=2530); probe 2188; train 102222 (c=101543, q=679).
- Baseline: pool 128008; held-out 21664 (q=69, c=21474); eval 4567
  (q=2000, c=2567); probe 2264; train 102209 (c=101539, q=670).
- Honest (non-SQuAD) eval queries: 69 before and after. Rulings added
  +9 train queries (670 -> 679) but did not change the honest eval
  query count.

## Metrics: ruled vs baseline

| head / slice | acc | eval FP | eval FN / query recall | probe FP |
|---|---|---|---|---|
| hybrid full (ruled) | 0.5684 | 0.0012 (3) | FN 0.976 | 0.0005 (1) PASS |
| hybrid full (base) | 0.5721 | 0.0008 (2) | FN 0.976 | 0.0022 (5) PASS |
| hybrid honest (ruled) | 0.9827 | 0.0012 (3) | query R 0.3913, FN 42/69 (0.6087) | - |
| hybrid honest (base) | 0.9833 | 0.0008 (2) | query R 0.3913, FN 42/69 (0.6087) | - |
| tiny full (ruled) | 0.9519 | 0.0047 (12) | FN 0.103 | 0.0041 (9) PASS |
| tiny full (base) | 0.9531 | 0.0074 (19) | FN 0.0975 | 0.0155 (35) MISS |
| tiny honest (ruled) | 0.9908 | 0.0047 (12) | query R 0.8261, FN 12 | - |
| tiny honest (base) | 0.9898 | 0.0074 (19) | query R 0.8841, FN 8 | - |
| skl_svc (ruled) | 0.923 | 0.0016 | FN 0.1725 (R 0.8275) | 0.0018, p99 1.728ms |
| skl_svc (base) | 0.9251 | 0.0016 | FN 0.169 (R 0.831) | 0.0013, p99 1.199ms |
| cnn (ruled) | 0.5585 | 0.0 | FN 1.0 (vacuous) | 0.0 |
| cnn (base) | 0.5621 | 0.0 | FN 1.0 (vacuous) | 0.0 |
| bert (ruled) | 0.996 | 0.0047 | FN 0.003 | 0.0018 |
| bert (base) | 0.9963 | 0.0051 | FN 0.002 | 0.0075 |
| classical probe (ruled) | - | - | - | 0.0023 PASS |
| classical probe (base) | - | - | - | 0.0053 MISS |
| hybrid latency p50/p99 (ruled) | - | - | - | 0.005 / 0.087 ms PASS |
| hybrid latency p50/p99 (base) | - | - | - | 0.004 / 0.072 ms PASS |

SUMMARY: `hybrid acc=0.5684 fp=0.0012 fn=0.976 probe_fp=0.0005 cnn_fp=0.0 cnn_fn=1.0`

## What improved

- Tiny-head probe FP 0.0155 -> 0.0041: now inside the 0.5% budget
  (was MISS, now PASS). Full-eval tiny FP 0.0074 -> 0.0047, also
  inside budget now.
- Classical probe FP 0.0053 -> 0.0023: now PASS.
- BERT probe FP 0.0075 -> 0.0018.
- Hybrid probe FP 0.0022 -> 0.0005 (already passing).

## What did not

- skl_svc router-only: flat (FP 0.0016 unchanged, FN 0.169 -> 0.1725,
  probe 0.0013 -> 0.0018). Still the only passing high-recall
  standalone shape.
- Tiny honest-slice query recall regressed 0.8841 -> 0.8261 (FN 8 -> 12).
- char-CNN still predicts command always (FN 1.0); FP=0 remains vacuous.

## Binding failure (query recall): NOT moved

- Hybrid honest-slice query recall is 0.3913 before and after; FN is
  42/69 = 0.6087 in both runs. Full-eval hybrid FN is 0.976 in both.
- The 120 rulings changed train-query count by +9 and shifted
  eval/probe membership slightly, but the honest query side is still
  69 lines and the hybrid still misses the same 42 of them.
- Conclusion: relabeling the conflict queue did not fix query recall.
  The binding constraint remains the supply of honest query labels,
  as stated in the baseline report.
