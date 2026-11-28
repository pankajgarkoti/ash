# router + fallback: recommendation (29 Nov 2026)

Full numbers: `data/router-fallback-report.md` (+ `.json`). Harness:
`src/router_fallback.py`. Tests: `tests/test_router_fallback.py`.
Eval: committed `data/eval-v2*.jsonl` (2,000 query / 2,567 command + 2,264
probe, seed 7, session-disjoint). Nothing executed; exits are simulated.

## Recommendation

**Ship nothing with a fallback yet. Keep `skl_svc` router-only as the
reference head; the fallback question stays open until the FP cost is paid
with real typing data, not corpus simulation.**

Under the binding gates (eval FP < 0.5% AND probe FP < 0.5%, p99 < 50 ms)
the only passing high-recall combination is **TF-IDF SVC router-only**:
FP 0.16% / probe 0.13%, recall 0.831 full / 0.609 honest, p99 1.2 ms.
Hybrid router-only also passes (FP 0.08%) but recall 0.024 is a shell with
a `?` escape hatch, not a router.

## Why no fallback variant wins

| variant (skl_svc) | eval FP | probe FP | recall | honest recall |
|---|---|---|---|---|
| router_only | 0.0016 | 0.0013 | 0.831 | 0.609 |
| narrow | 0.0129 | 0.0155 | 0.998 | 0.942 |
| any / any_agent | 0.337 | 0.344 | 1.0 | 1.0 |
| any_guarded (comparison-only) | 0.201 | 0.182 | 1.0 | 1.0 |

(All four routers show the same pattern; hybrid narrow: FP 0.0121,
recall 0.9965.)

- **narrow misses FP by ~2.6x.** The 29 residual eval FPs are not noise:
  `volta help`, `p10k configure`, `qmake -project`, `home-manager
  generations`, `httpie cli check-updates` -- real tools whose first token
  appears <5x in train, so the simulator (correctly, on its model of the
  world) 127s them and the NL gate passes them. On a machine with the tool
  installed they exit 0 and never fall back; on one without, agent rescue
  is arguably *correct*. The eval cannot tell the two apart, so the number
  stands as measured: the narrow rule converts unknown-command failures
  into agent turns, and that costs ~1.3% FP.
- **any / any_agent reproduce the lost broad design at ~0.34 FP.**
  Composition of the failure: 819/2,567 eval commands (32%) are tldr
  templates with `{{ }}` placeholders that fail literally, plus 1,602
  chain lines and 38 routine-exit-1 lines. No human types `{{ }}` into a
  shell, so real-typing FP would be far lower -- but on measured corpus
  data the variant is 67x over budget. The broad error-driven baseline
  (FP 48.55%) died the same death, just larger.
- **Override 2 (agent judges side effects) changes nothing in the firing
  numbers** -- `any_agent` fires exactly where `any` fires by construction.
  What it changes is the accounting: every rescue arrives with command,
  exit code, stdout/stderr, cwd and transcript. The agent-context audit
  (hybrid): 2,007 notfound-127, 767 parse/usage-2, 38 routine exit-1, 356
  chain-context, 0 destructive rescues. The judgment load is real but
  bounded: ~1.3% of rescues are benign routine-1 outcomes the agent must
  recognize as non-problems, and 75 destructive + ~1,520 chain lines per
  eval ran before any signal (exposure as context, not a veto).

## Honest slice (the load-bearing 69)

narrow rescues 38/42 hybrid FNs and 23/27 SVC FNs (recall 0.942 both).
The 7 blocked honest queries all fail one firewall rule,
`known-command-first`: `SSH into the pi and reboot it`, `reboot the pi
after you ssh in`, `rename all log files with todays date`, `find files
modified yesterday`, `which process is listening on port 8080`, `who is
logged in right now`, `help me untangle this git mess`. Each starts with
a real command word. That is the firewall working as specified -- and the
price of it.

## Latency

p99: hybrid 0.065 ms, skl_svc 1.2 ms, tiny 5.6 ms, onnx8 4.2 ms (max 107 ms
single-line outlier, still PASS on p99). Gate overhead per line: narrow
p99 0.10 ms, any_agent p99 0.036 ms. No agent turn latency claimed.

## What would change this

1. Real typing stream: replace `{{ }}` templates with what humans type;
   the any-variant FP is mostly template artifact.
2. More honest query labels (69 is thin; SQuAD overstates rescue rates).
3. Installed-command detection at runtime (hash the PATH) instead of the
   train-attested proxy (3,046 tokens, >=5x, train-only).
4. onnx8 numbers are approximate (reused v1-pool fine-tune, not a
   clean-room v2 fit).
