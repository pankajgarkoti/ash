# Blind-set construction and current improved-router numbers (3 Dec 2026)

## Blind set

`tools/blind_split.py` defines blind as the two existing held-out files:
`data/eval-v2.jsonl` (4567 lines: 2000 query, 2567 command) and
`data/eval-v2-probe.jsonl` (2264 commands). Total blind n=6831, 6831 unique
texts, 1010 unique (source, session) groups.

The training pool is every labelled line in the raw corpora listed in
`tools/router_data.py`, minus (a) every blind exact text, (b) every blind
(source, session) group, (c) every gold-vetoed `mixed` / `excluded` /
`out_of_scope` text, and (d) conflicting duplicate texts. Resulting pool
n=151105. Programmatic verification reports `exact_text_overlap=0` and
`source_session_group_overlap=0` between pool and blind. Full evidence,
including per-file drop counts, is printed by:

```sh
python3 tools/blind_split.py --out /tmp/opencode/blind-evidence.json
```

Key drops: `public_queries.jsonl` lost 1931 blind texts and 125525 lines in
blind (source, session) groups; `eval-v2-train.jsonl` needed no blind drop.

## Current improved router (prototype, not yet in the C binary)

A hashed-word/char logistic model was trained on the pool above (FNV-1a
feature hashing into 131072 buckets, signed features, word 1-3 grams, char
3-6 grams and generic shell-shape categories, `class_weight=balanced`).
Hyperparameters were picked on a group-disjoint 15% validation slice of the
pool, not on blind. With `C=2` and decision threshold 0.75 measured on that
validation slice, the prototype gives on blind:

| slice | query->command FN | command->query FP |
|---|---:|---:|
| full eval | 8 / 2000 | 4 / 2567 |
| command probe | 0 | 3 / 2264 |

So blind is not yet at zero; 14 misclassifications remain. The current C
`ash-route` binary is still the untouched packaged router until this model is
exported into `Src/ash_router_model.h` and implemented in `Src/ash_router.c`.
Work continues on the remaining generic feature gaps (shell syntax, command
first tokens, natural-language request phrasing) before the PR.
