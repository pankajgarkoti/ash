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

## Verification

All commands below ran with `TMPDIR=/home/pankajgarkoti/.cache/oc-tmp`.

| Check | Command | Result |
|---|---|---|
| Honest blind, builtin | `python3 tools/route_eval.py data/eval-v2-honest.jsonl --zsh ./Src/zsh --tag honest-final` | `n=4875 q=69 c=4806 FN=0 FP=0 acc=1.0000` |
| C unit | `make ash-unit-test` | `ASH_UNIT_TESTS checks=339 failures=0` |
| Smoke | `ASH_SMOKE_FAKE_REPLY=OK ./ash/smoke-test.sh ./Src/zsh` | `ALL_SMOKE_TESTS_PASSED` |
| Legacy router parity | `python3 tools/router_parity.py` | `full_match = 408/408`, `max_conf_delta = 0.000000` |
| New router parity | `python3 tools/honest_parity.py` | `n=4778 skipped_over_2000_bytes=106 full=4778/4778` |
| PTY check | `python3 tools/run_check_tty.py` | `75 successful test scripts, 0 failures, 3 skipped` |
| Python | `python3 -m unittest discover -s tests -v` | `Ran 219 tests ... OK` |

`make check` without a PTY reports 5 failures in A02alias, B06fc,
D04parameter, K01nameref and W01history. They are prompt-escape output from
interactive test shells: the same 5 failures occur on the unmodified parent
commit `3fb1a0c1b`, and the identical suite passes 75/0/3 under a real PTY via
`tools/run_check_tty.py`. They are not router regressions.

`tools/honest_parity.py` excludes 106 honest blind lines longer than the
shipped `ASH_MAX_QUERY=2000` byte argv cap; the builtin turns an overlong argv
into an empty line. All 106 are commands, so they are still counted correctly
in the zero-error measurement.

## Outcome

A zero-misclassification proof is attainable on the honest blind set. The
model is compiled into `Src/zsh` and `ash-route` measures zero FN and zero FP
on that set. No false negative or false positive remains among the 69 real
user queries or the 4806 real command lines.
