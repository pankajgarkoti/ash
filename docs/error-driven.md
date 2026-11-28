# docs/error-driven.md — error-driven fallback benchmark (result)

Date: 29 Nov 2026. Status: measured. Code: `src/error_driven.py`.
Tests: `tests/test_error_driven.py`. Report: `data/error-driven-report.md`
(+ `.json`). eval_v2 was absent, so the protocol below stands in; re-run
the harness unchanged when `data/eval_v2*.jsonl` lands.

## Verdict (one line)

**Hybrid router wins.** Error-driven fallback ties on balanced accuracy
within noise but MISSES the FP budget 97x (0.4855 vs <0.005) and runs
before it judges — keep it as an L2 backstop at most, never the decider.

## What was benchmarked

The alternative from `~/Desktop/notes/orchestrator/plans/ash-error-driven-alternative.md`:
default to shell; on parse errors / exit 126-127 / selected usage errors,
hand command+exit+stderr+cwd+transcript to the agent; never trigger on
grep-no-match, diff, test-false, systemctl-is-active, intentional failures.

Simulator (`src/error_driven.py`, deterministic, NEVER executes):
`zsh -n` parse check (static fallback) + first-token `command -v`-equivalent
(KNOWN_CMDS ∪ PATH) + fixed usage-error whitelist + fixed exclusion list +
destructive-prefix detector for exposure counting. No model call per line.

## Numbers (seed 7, same session-disjoint 80/20 split as `src/tinylm.py`)

Full held-out (n=25,557; 25,511 cmd / 46 query):
hybrid acc 0.9966, FP 63 (0.25% PASS), FN 24 (52.2%)
vs error acc 0.5153, FP 12,386 (48.55% MISS by 97x), FN 2 (4.3%).

Balanced (n=92; all 46 queries + 46 sampled commands):
hybrid acc 0.739 vs error 0.728 — tie within noise (CIs ±~10pp).
Coverage of query slice: hybrid 0.478 vs error 0.957.

Low band (classical conf<0.95, n=179):
hybrid 0.832 vs error 0.078 — the uncertain slice is rare single-token
commands the static 127-check cannot tell from prose.

Stress stream (120k cycled held-out):
hybrid FP 0.24% / FN 52.1% vs error FP 48.58% / FN 4.65%.

Latency: hybrid p50/p99 0.004/0.066ms;
error simulator warm-cache 0.019/0.107ms, cold `zsh -n` spawn ~3.1/5.6ms
(inside 50ms, ~100-600x the router; deployment happy-path is zero pre-exec,
failure path pays a real shell failure + agent turn).

Side effects: 148 destructive lines would-run under both (6 with
chain-after-destructive, e.g. `git reset --hard … && …`). No query-labeled
destructive line in held-out, but the mechanism is structural: error-driven
executes BEFORE any fallback can fire; the router intercepts pre-execution.

## Why error-driven loses

Rare-but-real single-token commands (`urxvt`, `buzzphrase`, tldr one-shots
outside the known list and this machine's PATH) fail 127 and get handed to
the agent — exactly the FP mass the router's hybrid gate was built to hold.
Error-driven has no prior over "real command I haven't installed", so the
command-heavy tail becomes agent spam. Its query-coverage edge is real but
bought with run-first exposure plus a shell-failure round-trip per query.

## Limitations

Static simulation credits only parse/127/usage failures; runtime semantic
failures (`docker yesterday`) would also fall back in deployment (coverage is
a lower bound, bought by running first). 127s are PATH-dependent. Query side
is thin (46 lines). Re-run on eval_v2 when it lands.

## Ship decision

Do NOT ship error-driven as the decider. Optional follow-up: L2 backstop
(shell-first, agent-on-triggered-failure) BEHIND the router's pre-execution
intercept for destructive prefixes, with the exclusion list as the trigger
contract. No paid spend, no model call, no merge — bench branch only.
