# Conversational router data: authored CSVs, retrain and verification

Branch: `agent/router-conversational`, commit `ac99c9bb237810593bf2589a532cf989c4fc1728`.
Pull request: https://github.com/pankajgarkoti/ash/pull/42 (open, not merged).

## Deliverables

- `data/synthetic-conv-A.csv`: 10,000 data rows plus header, split `A`, training only.
- `data/synthetic-conv-B.csv`: 10,000 data rows plus header, split `B`, held-out validation only.
- Columns: `text,label,category,split`, one example per row.
- `data/synthetic-conv-evidence.json`: machine-readable counts and disjointness evidence.

Both files were authored directly in diverse batches by pinned model turns
(`opencode-go/hy4-flash#high`). No generator script, template expander, fixed
seed or scripted combination is part of the deliverable. Rows were shuffled with
OS entropy before being written. `A` is the only synthetic file in the training
pool; `B` is never read for fitting or threshold selection.

## Category distribution

Each file has exactly 1,000 rows in every category, 5,000 queries and 5,000
commands:

| Category | Label | A | B |
|---|---|---:|---:|
| short_greeting | query | 1000 | 1000 |
| acknowledgement | query | 1000 | 1000 |
| short_natural_request | query | 1000 | 1000 |
| normal_query | query | 1000 | 1000 |
| query_looks_like_command | query | 1000 | 1000 |
| normal_command | command | 1000 | 1000 |
| command_looks_like_query | command | 1000 | 1000 |
| normal_command_with_path | command | 1000 | 1000 |
| normal_command_with_env | command | 1000 | 1000 |
| normal_command_multiword | command | 1000 | 1000 |

## Uniqueness and disjointness

Source is derived as `synthetic-A` / `synthetic-B` from the `split` column and
session as the row ordinal in the shuffled CSV. Evidence in
`data/synthetic-conv-evidence.json` (all numbers zero):

| Check | Exact text | Source/session group |
|---|---:|---:|
| A vs B | 0 | 0 |
| A vs raw blind (`eval-v2.jsonl`, `eval-v2-probe.jsonl`) | 0 | 0 |
| B vs raw blind | 0 | 0 |
| A vs honest blind | 0 | 0 |
| B vs honest blind | 0 | 0 |
| A vs all blind files checked | 0 | 0 |
| B vs all blind files checked | 0 | 0 |

Blind files checked: `eval-v2.jsonl`, `eval-v2-probe.jsonl`,
`eval-v2-honest.jsonl`, `eval-v2-ruled.jsonl`, `gold-labels-ruled.jsonl`.
Unique texts: A 10,000, B 10,000, A and B together 20,000.

## Training and threshold selection

Command:

```
python3 tools/train_honest_router.py --threshold-csv data/synthetic-conv-A.csv --eval-csv data/synthetic-conv-B.csv
```

Output:

```
BLIND_EVIDENCE {'pool_n': 160867, 'blind_n': 4875, 'exact_text_overlap': 0, 'source_session_group_overlap': 0, 'blind_unique_texts': 4875, 'blind_unique_groups': 586}
THRESHOLD_FROM_TRAINING_CSV file=data/synthetic-conv-A.csv best=((4, 1, 3), 3, 1, -0.09999999999999831)
BLIND FN=0 FP=0 n=4875
HELDOUT_EVAL (evaluation only, not used for threshold) file=data/synthetic-conv-B.csv n=10000 FN=0 FP=0
SAVED models/oc-honest-router.json (5918931 bytes) threshold=-0.100000 intercept=0.424782
TOTAL_SEC 175.7
```

Exit code 0. The threshold is chosen only from the training split A; B, the
honest blind set and the raw blind files are never used for fitting or
threshold selection.

## Export and build

```
python3 tools/export_honest_router.py --check
```

```
wrote Src/oc_honest_router_model.h (4348475 bytes): weights=262144 threshold=-0.100000
check: header contains weights and threshold: OK
```

```
touch Src/ash_router.c && make -j4
```

```
BUILD_OK
```

The `touch` is needed because the generated header is not currently a make
dependency of `Src/ash_router.o`; without it the old object survives and the
builtin reports stale decisions.

## Builtin decisions on the reported lines

`ash-route` in the freshly built `./Src/zsh`:

```
'hi'                                   query    conf=0.777  via=honest-model
'hello there'                          query    conf=0.995  via=honest-model
'hey there'                            query    conf=0.997  via=honest-model
'okay'                                 query    conf=0.739  via=honest-model
'can you switch us to the home dir'    query    conf=1.0    via=honest-rule
'what can you do'                      query    conf=1.0    via=honest-rule
'how much swap?'                       query    conf=1.0    via=honest-rule
'git status'                           command  conf=0.967  via=honest-model
'ls -la'                               command  conf=1.0    via=honest-rule
'make test'                            command  conf=0.984  via=honest-model
'cd ~ && pwd'                          command  conf=1.0    via=honest-rule
```

## Route evaluation on the shipped builtin

```
python3 tools/route_eval.py data/eval-v2-honest.jsonl data/eval-v2.jsonl data/eval-v2-probe.jsonl data/synthetic-conv-B.csv --zsh ./Src/zsh --tag final
```

```
data/eval-v2-honest.jsonl zsh=./Src/zsh n=4875 q=69 c=4806 FN=0 FP=0 acc=1.0000 -> /tmp/opencode/final-eval-v2-honest.json
data/eval-v2.jsonl zsh=./Src/zsh n=4567 q=2000 c=2567 FN=1 FP=0 acc=0.9998 -> /tmp/opencode/final-eval-v2.json
data/eval-v2-probe.jsonl zsh=./Src/zsh n=2264 q=0 c=2264 FN=0 FP=3 acc=0.9987 -> /tmp/opencode/final-eval-v2-probe.json
data/synthetic-conv-B.csv zsh=./Src/zsh n=10000 q=5000 c=5000 FN=0 FP=0 acc=1.0000 -> /tmp/opencode/final-synthetic-conv-B.json
```

The one `eval-v2` FN is the published `public-squad` trivia exclusion
(`Why would a knuckle -space count be used to determine months?`). The three
`eval-v2-probe` FPs are the published documentation-prose exclusions. Both are
outside `tools/honest_blind.py` and unchanged by this work.

## Other verification

| Check | Command | Result |
|---|---|---|
| C unit | `make ash-unit-test` | `ASH_UNIT_TESTS checks=334 failures=0` |
| Smoke | `ASH_SMOKE_FAKE_REPLY=OK ./ash/smoke-test.sh ./Src/zsh` | `ALL_SMOKE_TESTS_PASSED` |
| Legacy router parity | `python3 tools/router_parity.py` | `full_match = 408/408`, `max_conf_delta = 0.000000` |
| New router parity | `python3 tools/honest_parity.py` | `n=4778 skipped_over_2000_bytes=106 full=4778/4778` |
| Python | `python3 -m unittest discover -s tests -v` | `Ran 228 tests ... OK` |

`ash/smoke-test.sh` was updated so `hi` is asserted as a query routed to the
agent, while `ls` and `git status` still pass through to zsh.

## Code changes

- `tools/router_data.py`: loads authored split A into the training pool with
  derived source/session metadata; split B is deliberately not in any pool
  list. Authored rows are exempt from the mined-corpus veto because their
  labels come from the author, not from shell shape.
- `tools/train_honest_router.py`: adds `--eval-csv` (evaluation only) and
  `--threshold-csv` (threshold selection from training split A only).
- `tools/route_eval.py`: accepts CSV eval files as well as JSONL.
- `ash/smoke-test.sh`: greeting expectation updated.
- `Src/oc_honest_router_model.h` and `models/oc-honest-router.json`: regenerated.
