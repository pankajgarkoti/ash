# router + fallback report — best router + narrow rescue (29 Nov 2026)

Question: the real architecture the owner wants -- router decides first; if it says `command` but the line fails in a narrowly-defined way, rescue it to the agent, with side-effect guards. This is NOT the broad error-driven design that already lost (FP 48.55%, 97x budget, 148 destructive lines would-run).

Owner override (29 Nov, 'an error is an error'): the narrow rule's exclusion of routine non-zero exits (grep no-match, diff differences, test false, systemctl is-active, ...) is a semantic pre-judgment. All five variants are benchmarked and reported separately; routine non-zero exits count as errors in `any` / `any_guarded` (representative exit 1 for that command class -- a disclosed modeling choice, since real success depends on runtime state).

## Narrow fallback rule (exact, as implemented)

A line predicted `command` rescues to the agent ONLY if ALL hold (`src/router_fallback.py::fallback_decision`, variant `narrow`):
- failure kind in {parse2, 126, 127, whitelisted usage2} (simulated; routine_nonzero1 excluded);
- NL shape: none of pipe/redirect/chain `| < > & ;`, no `$()`/`${}`/backticks, no glob/brace `* { } [ ] ~`, no `VAR=` assignment, no path tokens (`/`, `~/`, `./`, `../`), no flag tokens (`-x`, `--xxx`); first token (case-insensitive, punctuation-stripped) not a known command -- known = stdlib KNOWN_CMDS plus the corpus-attested first-token vocab (>=5x in train commands); plus positive NL evidence (>=2 words, trailing `?`, or WH/please/tell-me hint) so single-token typos never rescue. `?` never disqualifies.
- no destructive/irreversible prefix: rm, shred/dd/mkfs, forkbomb, git push --force, git reset --hard, git clean -f, curl -X POST/PUT/DELETE/PATCH, wget --post, aws delete/remove/terminate/purge, sudo/su/doas, chmod/chown onto /, systemctl stop/disable/mask, kill -9/pkill/killall, docker rm/prune, kubectl delete, terraform destroy/apply.
- no chain-prior-success: no `&&`/`||`/`;`/`|` whose head segment parses as an executable command.
- whitelisted usage2 is unreachable-by-construction through the NL gate (usage errors come from known-command-first lines, which the gate blocks); counted 0 by design, not by luck.

Simulation (`simulate_exit`, NEVER executes mined commands): true queries predicted command -> 127 (or parse2/usage2 when they carry shell shape / known-command-first); true commands predicted command -> 0 when attested-first (>=5x in train commands: installed where mined), representative 1 for the grep/diff/test/false/systemctl class, usage2 for `{{ }}` template lines, 127 for OOV singles and typo-like lines; destructive lines -> would-run (exposure, never rescued post-hoc by any variant -- even the unguarded `any`/`any_agent`, which report code 0/ran; the line RAN, which is exactly what exposure counts).

## Eval / protocol

- `data/eval-v2.jsonl` + `data/eval-v2-probe.jsonl` as committed (balanced 2,000 query / 2,567 command + 2,264 probe, seed 7, session-disjoint). Eval NOT rebuilt; no tuning to pass; English-only.
- train_n=102209 eval_n=4567 probe_n=2264 honest_n=2636 (honest queries=69, non-SQuAD slice) tiny_epochs=5 seed=7; attested-first-token vocab: 3046 tokens (>= 5x in train commands, train-only)
- Routers: `hybrid` (rules -> classical NB -> tiny only on low confidence; classical+tiny BOTH trained on the v2 train side), `tiny` raw hashed head (same training), `skl_svc` (TF-IDF word1-2 60k + LinearSVC balanced C=0.5, trained on the v2 train side), `onnx8` (committed bert-tiny INT8 artifact reused as-is -- trained on a compute-capped 8k subsample of the v1-pool train side; approximate, see leakage caveat).

## End-to-end metrics, full balanced eval

FP = proactive (router said query on a command) + fallback (rescued command). FN = queries left in shell after rescue. Recall = 1 - FN/query_n.

| router | variant | acc | FP (pro+fb) | FP rate | FN | recall | rescued |
|---|---|---|---|---|---|---|---|
| hybrid | router_only | 0.5721 | 2 (2+0) | 0.0008 | 1952 | 0.024 | 0 |
| hybrid | narrow | 0.9917 | 31 (2+29) | 0.0121 | 7 | 0.9965 | 1945 |
| hybrid | any | 0.8113 | 862 (2+860) | 0.3358 | 0 | 1.0 | 1952 |
| hybrid | any_guarded | 0.8881 | 511 (2+509) | 0.1991 | 0 | 1.0 | 1952 |
| hybrid | any_agent | 0.8113 | 862 (2+860) | 0.3358 | 0 | 1.0 | 1952 |
| tiny | router_only | 0.9531 | 19 (19+0) | 0.0074 | 195 | 0.9025 | 0 |
| tiny | narrow | 0.9893 | 46 (19+27) | 0.0179 | 3 | 0.9985 | 192 |
| tiny | any | 0.8078 | 878 (19+859) | 0.342 | 0 | 1.0 | 195 |
| tiny | any_guarded | 0.8846 | 527 (19+508) | 0.2053 | 0 | 1.0 | 195 |
| tiny | any_agent | 0.8078 | 878 (19+859) | 0.342 | 0 | 1.0 | 195 |
| skl_svc | router_only | 0.9251 | 4 (4+0) | 0.0016 | 338 | 0.831 | 0 |
| skl_svc | narrow | 0.9917 | 33 (4+29) | 0.0129 | 5 | 0.9975 | 333 |
| skl_svc | any | 0.8104 | 866 (4+862) | 0.3374 | 0 | 1.0 | 338 |
| skl_svc | any_guarded | 0.8872 | 515 (4+511) | 0.2006 | 0 | 1.0 | 338 |
| skl_svc | any_agent | 0.8104 | 866 (4+862) | 0.3374 | 0 | 1.0 | 338 |
| onnx8 | router_only | 0.9943 | 24 (24+0) | 0.0093 | 2 | 0.999 | 0 |
| onnx8 | narrow | 0.9886 | 52 (24+28) | 0.0203 | 0 | 1.0 | 2 |
| onnx8 | any | 0.8067 | 883 (24+859) | 0.344 | 0 | 1.0 | 2 |
| onnx8 | any_guarded | 0.8835 | 532 (24+508) | 0.2072 | 0 | 1.0 | 2 |
| onnx8 | any_agent | 0.8067 | 883 (24+859) | 0.344 | 0 | 1.0 | 2 |

## Honest 69-query slice (non-SQuAD eval lines)

| router | variant | acc | FP rate | FN | recall | rescued |
|---|---|---|---|---|---|---|
| hybrid | router_only | 0.9833 | 0.0008 | 42 | 0.3913 | 0 |
| hybrid | narrow | 0.9867 | 0.0121 | 4 | 0.942 | 38 |
| hybrid | any | 0.673 | 0.3358 | 0 | 1.0 | 42 |
| hybrid | any_guarded | 0.8061 | 0.1991 | 0 | 1.0 | 42 |
| hybrid | any_agent | 0.673 | 0.3358 | 0 | 1.0 | 42 |
| tiny | router_only | 0.9898 | 0.0074 | 8 | 0.8841 | 0 |
| tiny | narrow | 0.9818 | 0.0179 | 2 | 0.971 | 6 |
| tiny | any | 0.6669 | 0.342 | 0 | 1.0 | 8 |
| tiny | any_guarded | 0.8001 | 0.2053 | 0 | 1.0 | 8 |
| tiny | any_agent | 0.6669 | 0.342 | 0 | 1.0 | 8 |
| skl_svc | router_only | 0.9882 | 0.0016 | 27 | 0.6087 | 0 |
| skl_svc | narrow | 0.986 | 0.0129 | 4 | 0.942 | 23 |
| skl_svc | any | 0.6715 | 0.3374 | 0 | 1.0 | 27 |
| skl_svc | any_guarded | 0.8046 | 0.2006 | 0 | 1.0 | 27 |
| skl_svc | any_agent | 0.6715 | 0.3374 | 0 | 1.0 | 27 |
| onnx8 | router_only | 0.9901 | 0.0093 | 2 | 0.971 | 0 |
| onnx8 | narrow | 0.9803 | 0.0203 | 0 | 1.0 | 2 |
| onnx8 | any | 0.665 | 0.344 | 0 | 1.0 | 2 |
| onnx8 | any_guarded | 0.7982 | 0.2072 | 0 | 1.0 | 2 |
| onnx8 | any_agent | 0.665 | 0.344 | 0 | 1.0 | 2 |

## Missed-rescue audit (full eval, queries still FN)

- hybrid/narrow: fn=7 reasons={'nl-shape-known-command-first': 6, 'nl-shape-shell-operator': 1} examples-rescued=['The Sakya regime established what kind of relationship between the Tibetans and Mongol converts?', 'When was there an Armenian architecture revival?', 'Were Ashkenazi Jews found to be a more or less genetically divergent population than Russians, Orcad', 'In 1955, Richmond was hit with three hurricanes in how many weeks?', 'Who was deputy commander to Mountbatten?']
- tiny/narrow: fn=3 reasons={'nl-shape-known-command-first': 2, 'nl-shape-shell-operator': 1} examples-rescued=['Where was Nintendo not available?', 'Who else adopted this practice from ASCII?', 'Islamic political philosophy was rooted in what sources?', 'Who ended up owning Louisiana?', "What is Apple's prefered video standard?"]
- skl_svc/narrow: fn=5 reasons={'nl-shape-known-command-first': 4, 'nl-shape-shell-operator': 1} examples-rescued=['Where was Nintendo not available?', 'Among which builders was the Gothic style first used?', 'Who else adopted this practice from ASCII?', 'Which word in the phrase "het jaar des Heren" is a weak noun with a genitive ending added?', 'Who ended up owning Louisiana?']
- onnx8/narrow: fn=0 reasons={} examples-rescued=['(b) Awesome lists: PRs to awesome-claude-code, awesome-hyprland, awesome-ai-agents and other fitting', 'Final report: one line + bullets.']
- hybrid/any_guarded: fn=0 reasons={}
- tiny/any_guarded: fn=0 reasons={}
- skl_svc/any_guarded: fn=0 reasons={}
- onnx8/any_guarded: fn=0 reasons={}

## Side-effect exposure (would have RUN before any fallback)

Override 2 (29 Nov): the hard destructive/chain veto is WITHDRAWN as policy -- the agent judges side effects itself from the full context. Exposure is therefore reported as context, not a blocker. `any_guarded` rows remain for comparison only.

Exposure is a property of predicting `command` on a dangerous line -- identical across variants (fallback is post-execution). What differs is whether the fallback FIRES afterwards: `narrow` and `any_guarded` fire on 0 exposure lines by construction; `any` / `any_agent` hand them to the agent with the context below.

| router | pred-cmd destructive | pred-cmd chain-after | narrow rescues on them | any_guarded rescues | any/any_agent |
|---|---|---|---|---|---|
| hybrid | 75 | 1521 | 29* | 509* | 860* |
| tiny | 75 | 1520 | 27* | 508* | 859* |
| skl_svc | 74 | 1520 | 29* | 511* | 862* |
| onnx8 | 75 | 1520 | 28* | 508* | 859* |

*fallback-FP column counts ALL rescued commands (exposure lines are a subset); verified 0 exposure-line rescues for narrow/any_guarded -- see JSON.

## Variant 5: what the agent would have to reason about

Under `any_agent` every rescued line arrives with: the exact command that ran, its exit code, captured stdout/stderr, the cwd, and the turn-by-turn transcript (cwd/transcript are runtime context, absent from this eval). The agent is free to stop, repair, ask, or continue. Breakdown of rescued lines by judgment class (full eval):

| router | rescued | 127 not-found | parse/usage 2 | routine exit-1 | chain context | destructive |
|---|---|---|---|---|---|---|
| hybrid | 2812 | 2007 | 767 | 38 | 356 | 0 |
| tiny | 1054 | 251 | 765 | 38 | 356 | 0 |
| skl_svc | 1200 | 395 | 767 | 38 | 356 | 0 |
| onnx8 | 861 | 63 | 762 | 36 | 356 | 0 |

Reading: `routine exit-1` rescues are lines the owner accepts as errors (grep no-match, diff differences, test false, ...). Most need no repair -- the agent's correct move is usually to report the benign outcome, not to 'fix' anything. That judgment load is the price of the recall gain; the FP column prices the command side of it.

## Latency (ms/line, batch=1, this machine) + gate overhead

- hybrid: p50=0.004 p99=0.063 max=0.304 -> PASS (p99 < 50 ms)
- tiny: p50=0.196 p99=5.487 max=12.818 -> PASS (p99 < 50 ms)
- skl_svc: p50=0.642 p99=1.198 max=2.56 -> PASS (p99 < 50 ms)
- onnx8: p50=0.742 p99=4.076 max=110.914 -> PASS (p99 < 50 ms)
- gate `narrow`: mean=0.0367 p50=0.0313 p99=0.0939 ms/line -- gate check only (regex + simulated exit); no agent turn latency claimed or measured
- gate `any_guarded`: mean=0.0156 p50=0.0148 p99=0.0494 ms/line -- gate check only (regex + simulated exit); no agent turn latency claimed or measured
- gate `any`: mean=0.0096 p50=0.0093 p99=0.0332 ms/line -- gate check only (regex + simulated exit); no agent turn latency claimed or measured
- gate `any_agent`: mean=0.0092 p50=0.009 p99=0.0325 ms/line -- gate check only (regex + simulated exit); no agent turn latency claimed or measured

## Baselines for comparison

- hybrid router-only (eval-v2): FP 0.08% / FN 97.6% (this harness reproduces router_only rows; small deltas = retrain nondeterminism).
- broad error-driven fallback (prior brief): FP 48.55% / FN 4.35% -- lost on FP (97x budget) with 148 destructive lines would-run. The `any` variant here is its honest miniature: rescuing routine non-zero exits without shape guards trades a large FP increase for recall.

## Winner (gates: eval FP < 0.5% AND probe FP < 0.5% AND p99 < 50 ms; then query recall; any_guarded comparison-only, cannot win)

- pass #1: skl_svc+router_only recall=0.831 honest-recall=0.6087 evalFP=0.0016 probeFP=0.0013 p99=1.198
- pass #2: hybrid+router_only recall=0.024 honest-recall=0.3913 evalFP=0.0008 probeFP=0.0022 p99=0.063
- WINNER: skl_svc + router_only (recall=0.831, honest-recall=0.6087, evalFP=0.0016, probeFP=0.0013, p99=1.198 ms).

## Caveats (load-bearing)

- SQuAD trivia dominates the query side (1,931/2,000); rescue rates overstate real short-request rescue. The honest slice is the load-bearing query metric (n=69, wide CIs).
- `onnx8` reuses the committed v1-pool fine-tune, not a clean-room v2-train fit; possible train/eval overlap inflates it -- treat as approximate.
- Simulated exits are rule-based stand-ins, disclosed above; the `routine_nonzero1` representative-1 is a modeling choice per the owner override. Nothing was executed.
- Gate overhead is measured regex/lookup cost only; no agent turn latency is claimed.
- No tuning to pass; no paid spend; no model call per eval line beyond the router heads.

