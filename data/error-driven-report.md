# ash error-driven fallback vs hybrid router — benchmark

- Seed 7, use_zsh=True. eval_v2 not present in this worktree; protocol = same session-disjoint 80/20 split (seed 7) over gold+clean pool, balanced subset = all held-out queries + equal sampled held-out commands.
- Pool 128008 lines (gold+clean); train 102231, held-out 25557 (25511 command / 46 query), balanced subset n=92.
- FP budget <0.5%, p99 <50ms. eval_v2 absent: re-run when it lands.

## full held-out (n=25557)

- hybrid: acc=0.9966 fp=63 (rate 0.0025) fn=24 (rate 0.5217) cmdP/R=0.9975/0.9991 qP/R=0.2588/0.4783 coverage=0.4783
- error-driven: acc=0.5153 fp=12386 (rate 0.4855) fn=2 (rate 0.0435) cmdP/R=0.5145/0.9998 qP/R=0.0035/0.9565 coverage=0.9565
- side-effect exposure (destructive lines WOULD-RUN): hybrid=148 (query 0/cmd 148, chain-after-destructive 6) vs error=148 (query 0/cmd 148, chain-after-destructive 6) [error-driven runs BEFORE any fallback can fire]

## balanced held-out (n=92)

- hybrid: acc=0.7391 fp=0 (rate 0.0) fn=24 (rate 0.5217) cmdP/R=1.0/0.6571 qP/R=1.0/0.4783 coverage=0.4783
- error-driven: acc=0.7283 fp=23 (rate 0.5) fn=2 (rate 0.0435) cmdP/R=0.5/0.92 qP/R=0.6567/0.9565 coverage=0.9565
- side-effect exposure (destructive lines WOULD-RUN): hybrid=0 (query 0/cmd 0, chain-after-destructive 0) vs error=0 (query 0/cmd 0, chain-after-destructive 0) [error-driven runs BEFORE any fallback can fire]

## Low band (classical conf<0.95, n=179)

- hybrid: acc=0.8324 fp=30 fn=0
- error-driven: acc=0.0782 fp=164 fn=1

## Calibration (hybrid) / trigger mix (error-driven)

- hybrid conf 0.0-0.6: n=0 acc=None
- hybrid conf 0.6-0.8: n=0 acc=None
- hybrid conf 0.8-0.95: n=5 acc=0.4
- hybrid conf 0.95-1.01: n=25552 acc=0.9967
- error via=error:excluded-nonzero: n=479
- error via=error:not-found: n=7012
- error via=error:parse: n=5418
- error via=error:ran-ok: n=12648

## Stress stream (simulated 120000 lines, cycled held-out)

- hybrid: fp=291 (rate 0.0024) fn=112 (rate 0.5209)
- error-driven: fp=58195 (rate 0.4858) fn=10 (rate 0.0465)

## Latency (decision cost per line, this machine)

- hybrid: p50=0.004ms p99=0.069ms max=0.383ms
- error-driven simulator: p50=0.02ms p99=0.091ms max=0.472ms (WARM cache; cold `zsh -n` spawn measured ~3.1/5.6ms p50/p99 — inside 50ms but ~100-600x the router. Deployment happy-path pays zero pre-exec; failure path pays a real shell failure + agent turn — not measured here)

## Limitations (read before quoting this)

- Static simulation only models parse / 127-126 / whitelisted-usage failures. Runtime SEMANTIC failures (valid shell, existing command, wrong meaning — e.g. `docker yesterday`) would ALSO fall back in deployment after a real failure, so error-driven query coverage is a lower bound — bought by running first (side effects).
- 127s depend on this machine's PATH + the fixed known-command list. On a machine with those rare tools installed, some error FPs would instead run cleanly (fewer FPs, same run-first exposure).
- Query side is thin (46 held-out queries): balanced n=92, FN/coverage CIs are ±~10pp. Same caveat as docs/tinylm.md — more query labels, not a bigger model, is the fix.
- eval_v2 was absent: re-run this harness unchanged when `data/eval_v2*.jsonl` lands (protocol is seed-7 disjoint by design).


## Verdict

only the hybrid holds the FP budget; balanced accuracy is a tie within noise (hybrid 0.7391 vs error 0.7283, n=92 — CIs are ±~10pp; the query side is only 46 lines), query coverage hybrid=0.4783 error=0.9565, destructive-exposure hybrid=148 error=148 (chain-after-destructive hybrid=6 error=6). error-driven MISSES the FP budget by 97x (12386 real commands would hit the agent after a shell failure). WINNER: hybrid router (numbers + pre-execution safety).

