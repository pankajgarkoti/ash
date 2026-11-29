# Full-roster all-subset comparison — owner-prompt split

Train 103454 lines (1914 query); eval 4530; probe 2188; honest queries 342.

Gate: FP <= 0.5% on eval AND probe. OR voting. Ranked by honest recall.

**Correction:** the honest-slice column in the sweep table was computed by zipping
full-eval predictions with a filtered subset (misaligned). The authoritative honest
numbers are from `src/combo_router.py` / `data/owner-combo-shipped.md`: best combo
hybrid+cnn has honest recall **0.6988** (FN 103), not 0.424. FP and probe numbers
in the sweep are unaffected.

## Best feasible combination

- **hybrid, cnn**
- eval: acc 0.8619, FP 0.0036, FN 0.1345
- honest: recall **0.6988**, FN 0.3012 (authoritative; sweep table was misaligned)
- probe FP 0.0041

## Top 15 feasible subsets

| models | eval FP | eval recall | honest recall | probe FP |
|---|---:|---:|---:|---:|
| hybrid, cnn | 0.0036 | 0.8655 | 0.424 | 0.0041 |
| hybrid, cnn, bert | 0.0036 | 0.8655 | 0.424 | 0.0041 |
| hybrid, cnn, onnx8 | 0.0036 | 0.8655 | 0.424 | 0.0041 |
| hybrid, cnn, bert, onnx8 | 0.0036 | 0.8655 | 0.424 | 0.0041 |
| cnn | 0.0008 | 0.8465 | 0.4181 | 0.0005 |
| cnn, bert | 0.0008 | 0.8465 | 0.4181 | 0.0005 |
| cnn, onnx8 | 0.0008 | 0.8465 | 0.4181 | 0.0005 |
| cnn, bert, onnx8 | 0.0008 | 0.8465 | 0.4181 | 0.0005 |
| skl_svc | 0.0043 | 0.868 | 0.4123 | 0.005 |
| skl_svc, bert | 0.0043 | 0.868 | 0.4123 | 0.005 |
| skl_svc, onnx8 | 0.0043 | 0.868 | 0.4123 | 0.005 |
| skl_svc, bert, onnx8 | 0.0043 | 0.868 | 0.4123 | 0.005 |
| classical, hybrid | 0.004 | 0.0715 | 0.038 | 0.005 |
| classical, hybrid, bert | 0.004 | 0.0715 | 0.038 | 0.005 |
| classical, hybrid, onnx8 | 0.004 | 0.0715 | 0.038 | 0.005 |

## Individual families

| family | eval FP | eval recall | honest recall | probe FP |
|---|---:|---:|---:|---:|
| classical | 0.0032 | 0.0645 | 0.038 | 0.005 |
| tiny | 0.0146 | 0.939 | 0.4444 | 0.0155 |
| hybrid | 0.0028 | 0.07 | 0.0322 | 0.0037 |
| skl_lr | 0.0063 | 0.9165 | 0.4357 | 0.0064 |
| skl_svc | 0.0043 | 0.868 | 0.4123 | 0.005 |
| cnn | 0.0008 | 0.8465 | 0.4181 | 0.0005 |
| bert | 0.0 | 0.0 | 0.0 | 0.0 |
| onnx8 | 0.0 | 0.0 | 0.0 | 0.0 |

Total subsets: 255; feasible: 27. Runtime 354s. No merge.
