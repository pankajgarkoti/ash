# Best measured improved-router result (3 Dec 2026)

`tools/train_router.py` trains the best text-only replacement attempted. It
hashes word 1-2 grams, char 3-5 grams, learned query/command cue words,
first-token priors and 23 generic shell-shape indicators into 2**20 buckets,
fits `LogisticRegression(C=1, class_weight="balanced", solver="liblinear")`
on an 85% group-disjoint slice of the pool, and selects the decision
threshold (0.25) on the remaining 15%. The blind set is the 6831-line
eval + probe holdout defined in `tools/blind_split.py`; the verification is
`exact_text_overlap=0`, `source_session_group_overlap=0`.

Exact command:

```sh
python3 tools/train_router.py --out /tmp/opencode/router-v2-weights.npy
```

Fitted coefficients are saved as `models/owner-router-v2.npy`. This is a
measurement artifact, not yet the router compiled into `Src/zsh`: the
packaged binary still uses the original C model, whose baseline is in
`data/ocrouter-baseline.md`.

## Blind result

FN=5, FP=5 on 6831 blind lines (full eval 2000 queries / 2567 commands,
plus 2264 command probes). The 10 residual errors, with exact text:

1. `opencode-user | query | Commit to fix/zepto-rider-feed (conventional commit, no push, no PR).`
2. `adversarial | query | please clean up merged branches`
3. `public-squad | query | [REDACTED] agree with what?`
4. `orch-brief | query | (d) People: 10-20 personal notes to developers who post about agent workflows.`
5. `orch-brief | query | Same rules: local verification only with fake data (nothing reaches real workers), local checks + green Vercel preview, merge, confirm prod Ready. Report: orch-bus emit cod-fixes "RING DONE PR #…".`
6. `system-docs | command | Note that using a string with a leading '>' is equivalent to a file with the trailing content`
7. `system-docs | command | test				Unit- and regression tests, test suite of models`
8. `system-docs | command | Make sure all dependencies are up to date and make a sanity build`
9. `system-docs | command | Go back to the fix-something branch`
10. `public-nl2bash | command | who | awk '{print "The user " $1 " is on " $2}'`

## Separability assessment

This residual set is not genuinely separable by text alone. Several lines
are prose that was mined as a command (`Make sure all dependencies are up to
date and make a sanity build`, `Go back to the fix-something branch`,
`Note that using a string with a leading '>' ...`), while others are
adversarial natural-language requests deliberately shaped like commands
(`please clean up merged branches`, `Same rules: local verification only
...`). The same wording occurs under both labels in the training pool, so a
text-only model cannot satisfy both labels without memorising the holdout.
Changing thresholds trades FNs against FPs; larger hashes, char 6-7 grams,
character CNNs, SVMs and exact shell-shape slots were all measured and none
reached zero.

Per the brief, no PR is opened without zero blind misclassifications. The
packaged `Src/zsh` is unchanged by this measurement commit.
