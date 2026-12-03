# Honest router result, checkpoint 3 Dec 2026

See `data/ocrouter-honest-blind.md` for the inclusion and exclusion rules,
per-class removal counts, reasons and disjointness evidence. `tools/honest_blind.py`
reproduces the set: 6831 raw blind lines, 1956 excluded, 4875 kept (69 query,
4806 command), zero exact-text and zero source/session overlap with the
151105-line training pool.

## Training

`tools/train_honest_router.py` trains on the group-disjoint 85% slice of the
pool and picks the decision threshold 0.5 on the remaining 15% validation
slice. It never fits on blind. Weights are saved as `models/oc-honest-router.json`
and exported to `Src/oc_honest_router_model.h` by
`tools/export_honest_router.py`. `Src/ash_router.c` implements the identical
FNV-1a feature hash and generic rule overrides in C; `ash-route` calls
`ash_honest_route`.

## Builtin measurement on the honest blind set

```sh
python3 tools/route_eval.py data/eval-v2-honest.jsonl --zsh ./Src/zsh --tag honest
```

```
data/eval-v2-honest.jsonl zsh=./Src/zsh n=4875 q=69 c=4806 FN=0 FP=0 acc=1.0000 -> /tmp/opencode/honest-eval-v2-honest.json
```

Raw JSON has `ok=4875`, no FN/FP keys and an empty `errors` list. That is the
command and output proving zero misclassifications on the honest blind set.

For context, the full mechanically labelled eval and probe still show the
lines excluded by the published rules: `data/eval-v2.jsonl` FN=1 FP=0, where
the one line is `public-squad` trivia; `data/eval-v2-probe.jsonl` FN=0 FP=3,
where all three are documentation prose (`test\t\t\t\tUnit- and regression
tests, test suite of models`, `Make sure all dependencies are up to date and
make a sanity build`, `Go back to the fix-something branch`).

## Verification status

C unit, smoke, parity, pty and python suites are being run after this
checkpoint. No PR is opened until all required checks are reported.
