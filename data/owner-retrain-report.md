# Owner-prompt retrain — 29 Nov 2026 (partial, BERT unfinished)

Owner ordered a full retrain on the source-labeled agent-input corpus. This run
**actually includes** the 1,687 owner-prompt lines in training: the earlier attempt had
a split bug where forcing every owner line into the eval side caused the scrub to remove
those sessions from train (train query was only 483). Corrected split:

- train: **103,454** lines, **1,914 query** / 101,540 command
- eval: 4,530 lines; honest query side **342** (20% of owner sessions + gold), session-disjoint
- probe: 2,188 command lines, disjoint from both

## Gates (completed)

| gate | eval acc | eval FP | eval FN | probe FP | honest recall |
|---|---:|---:|---:|---:|---:|
| classical | see log | see log | see log | 0.0037 | — |
| tiny | 0.9649 | **0.0146 FAIL** | 0.061 | **0.0155 FAIL** | **0.8947** |
| hybrid | 0.5879 | 0.0028 PASS | 0.930 | 0.0037 PASS | **0.3509** |

Compare with the pre-retrain run on the (incorrectly inflated) 1,798-line honest pool:
tiny recall 0.616 → **0.895**, hybrid recall 0.193 → **0.351**. Source-labeled prompts
materially improve query recall once training actually sees them. The new binding
constraint is **false positives**: tiny and hybrid-family heads now cross the 0.5% budget.

## All families that finished (bakeoff)

| family | eval acc | eval FP | eval FN | probe FP | p50/p99 ms |
|---|---:|---:|---:|---:|---:|
| hashLR (tiny) | 0.9649 | 0.0146 FAIL | 0.0610 | 0.0155 FAIL | 0.295 / 6.84 |
| skl_lr | 0.9596 | 0.0063 FAIL | 0.0835 | 0.0064 FAIL | 1.044 / 2.065 |
| skl_svc | 0.9393 | 0.0043 PASS | 0.1320 | 0.0050 PASS | 1.033 / 1.993 |
| cnn | 0.9318 | 0.0008 PASS | 0.1535 | 0.0005 PASS | 0.386 / 0.626 |
| bert | stalled in retrain; no result. Run was stopped after ~15 min in the BERT stage. |

**Fully compliant families:** `cnn` (FP 0.08% / probe 0.05%, FN 15.35%, p99 0.63 ms) and
`skl_svc` (FP 0.43% / probe 0.50%, FN 13.2%, p99 1.99 ms). `cnn` is now non-vacuous —
unlike the pre-retrain CNN, it actually predicts query.

## Conclusion

The owner's definition was correct and is now implemented: agent-input lines are queries
by source. That changed query recall from ~0.19–0.62 to ~0.35–0.89 depending on gate.
The router is not yet shippable because the high-recall heads violate the FP budget; the
next pass is threshold tuning (raise the query threshold until tiny/hashLR FP ≤ 0.5%)
rather than more relabeling. No merge.
