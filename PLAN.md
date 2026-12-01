# ash — plan: tiny local router/classifier to deployable v1 and beyond

This is a planning and history document. The current product state is in
`README.md` and `docs/release-beta.md` (v0.1.1-beta); the router research
chronology that used to sit at the top of the README is preserved at the end
of this file.

Independent project (NOT a mAGI feature). First milestone: prove the router.
Hard part is the router; transcript is not expected to be a problem.
Model policy (owner overrides 28 Nov 2026): data volume is the lever — mine
everything (opencode user/assistant/tool text, orch bus, briefs, notes,
voice, public/licensed corpora, command datasets). Cost and label-volume are
no longer design constraints (downloads/installs/GPU training allowed); the
ONLY hard gate is latency p99 < 50 ms on this machine, with FP < 0.5% held
structurally by the hybrid gate. Paid GPU/cloud spend needs an exact bussed
need + owner approval first — no autonomous payment.

Owner corrections applied (28 Nov 2026): configurable intervention levels
(default conservative shell-first); turn-by-turn transcript with internal tool
calls redacted at turn end (output = command output or agent reply, no
tool-call log); config = `.zshrc` + a few `ash_*` additions (no separate DSL);
prompt always includes cwd, agent gets a broader-than-usual view, unified
transcript/history may make extra state sharing unnecessary; interactive
programs = agent only learns started/finished; e2e unexpected-behaviour counts
come later, don't over-invest now; agent session/loop/tool-calling is custom to
ash, session lives in a standard Unix dir under `~`.

## 1. What "done" means for the router v1

1. `src/baseline.py` (or its successor) trains on a labeled corpus and emits a
   versioned artifact in `models/` (<5 MB) plus an eval report.
2. Held-out eval on real local history (not just synthetic) meets the budget:
   **overall accuracy >98%, false-positive rate (real command routed to agent)
   <0.5%**, false-negative rate (real query sent to shell) <5%.
   False positives are the binding constraint: one `git st` hijacked by the
   agent destroys trust; a missed query just prints a shell error and is
   recoverable. Threshold is tuned for FP, not for raw accuracy.
3. Latency: **p99 routing decision <50 ms on CPU**, measured by `src/bench.py`
   on this machine. Target is actually <5 ms; 50 ms is the ceiling.
4. Shadow-mode log: router runs beside the real shell, classifies, logs
   confidence, takes NO agent action. A week of real typing with zero
   complaints + FP budget holding = ship.
5. No shell patching, no agent execution, no network calls in v1.
   Router is fully local and never sends typed text anywhere.

## 2. Recommended approach: rules + classical classifier first, tiny LM only if needed

**Recommendation: classical, not a fine-tuned LM, for v1.**
Concretely: deterministic rules (sigils, shell-shape tests) in front of a
linear / Naive-Bayes bag-of-words classifier, TF features, trained on CPU in
seconds. This repo's `src/baseline.py` is that pipeline running end-to-end
today on a tiny synthetic seed (stdlib only, no dependencies).

Why, in one paragraph each:

- *Classical classifier.* A command/query decision on a single short line is a
  shallow lexical problem (`sudo apt install` vs `how do I…`). Linear models
  hit high-90s accuracy with a few thousand labels, train in seconds on CPU,
  infer in <1 ms, serialize to kilobytes of JSON, and expose per-feature
  weights so a false positive is debuggable. Data need: ~2–5k labeled lines
  (majority real local history) to clear the FP budget.
- *Fine-tuned tiny model (e.g. 10–30M-param quantized transformer exported to
  ONNX).* Better only at genuinely ambiguous lines ("mixed" cases, terse
  fragments like `docker yesterday`). Costs: needs 10–50k labels to beat the
  linear baseline reliably, needs GPU time for training/eval sweeps, and lands
  at ~15–40 ms/line on CPU even quantized — inside the 50 ms budget but with
  no headroom for speculative-per-keystroke use. Keep as the fallback if the
  classical model plateaus below the FP budget on the ambiguous slice.
- *Hybrid (recommended path if classical plateaus).* Rules → classical model →
  tiny LM only on low-confidence lines (the ~3–5% the linear model is unsure
  about). Pays LM latency only where it helps, keeps p99 under budget, and
  bounds how much labeled data the LM needs (disagreement mining on the
  uncertain slice). Decision point: after shadow-mode eval (section 3, step 4).

Training/eval setup (same for all three options):

- Corpus: `data/*.jsonl` in the schema in `src/schema.py`
  (`text`, `label` ∈ {command, query, mixed}, `source`, redacted before write).
- Split: stratified 80/10/10 train/dev/test, plus a **held-out real-history
  set never used in training** as the FP gate.
- Metrics: accuracy, FP rate (command→query), FN rate, calibration of
  confidence (low-confidence mass must route to the one-line confirm, never
  silently to the agent), and p50/p99 latency from `src/bench.py`.
- Rule: never train on unredacted text; `src/redact.py` runs before any write
  to `data/`.

## 3. Realistic chronology: data collection → deployable v1

| Step | What | Duration (active / elapsed) | Depends on |
|------|------|-----------------------------|------------|
| 0. Scaffold (THIS commit) | repo, schema, redact, ingest (read-only history inventory), labeling guide, stdlib baseline + eval + bench on synthetic seed | 0.5 day | — |
| 1. Labeling | label ~500-line real-history sample using `LABELING.md` levels; double-pass the ambiguous ~10% | 4–6 h active over 3–5 days | step 0 |
| 2. Baseline + threshold tuning | train classical model on synthetic + labeled real lines; tune threshold for FP <0.5%; eval on held-out history | 1–2 days active | step 1 |
| 3. Agent-driven stress campaign | EXPANDED 28 Nov (local sim): `src/stress.py` now pools the gold set + CLEAN corpora only (`data/gold_labels.jsonl`, `agent_commands`, `voice_queries`, `hard_cases`, `system_docs`, `public_commands` — 102,231 binary train lines, session-disjoint 80/20 split seed 7, 25,557-line held-out side, 3,818 sessions). Report: `data/stress-report.md`. Result: **accuracy 99.5%, FP 435/119,629 (0.36%, budget PASS)**, FN 114/217 (52.5% — query-side eval is thin, CIs wide). FP mass is rare single-token tldr commands the NB vocab misses; FN mass is brief-prose queries the shell-shape rules keep in shell; see `data/corpus-report.md`. The old mechanical pool (~344k lines, FP 0.58% MISS / FN 84.8%) is retired. Pre-expansion result (60-line seed train, disjoint eval): FP 5/105,428 (0.005%, PASS), FN 94.5% (Hindi OOV). 1–2 day real-typing sanity remains. **Eval-v2 29 Nov (balanced re-gating, `src/eval_v2.py` → `data/eval-v2-report.md`): eval 4,567 (2,000q/2,567c) + 2,264 probe, train-first stratified split. Hybrid FP 0.08% / probe 0.22% PASS, FN 97.6% — query recall, not FP, is now the binding failure; only standalone TF-IDF SVC clears FP (0.16%/0.13%); CNN v1 "zero FP" exposed as vacuous (FN 100%); bert 99.63%/FP 0.51% misses by 1 line. All p99 < 5.5 ms.** | 1–2 days active + 1–2 days real sanity | step 2 |
| 4. Harden or hybridize | GOLD-MERGE 28 Nov: classical AND tiny retrained on the 102,231-line gold+clean train side; `src/tinylm.py --benchmark` → `models/tinylm-v1.json` (163,944 bytes). Hybrid: **held-out 99.66% / low-band 83.2% (n=179) / probe FP 6/2000 = 0.30% (PASS)** / classical p99 0.04 ms, tiny p99 ~5 ms. Tiny raw: 99.08% standalone but 0.9% FP — never standalone. Full bake-off (`src/bakeoff.py` → `data/bakeoff-report.md`): stdlib hashLR, sklearn LR/SVC, torch char-CNN, fine-tuned bert-tiny (CPU, compute-capped 8k subsample, disclosed), ONNX INT8 — same split, per-line CPU latency, p99 < 50 ms gate for all. Caveat: query-side eval is thin (46 held-out queries — the clean pool is command-heavy), so FN/low-band CIs are wide; honest next step is more query labels, not a bigger model. **Eval-v2 29 Nov (`data/eval-v2-report.md`) re-gated on a balanced 4,567-line eval (2,000q/2,567c): the thin-query caveat is now closed on the SQuAD-filled side but open on the honest 69-query slice (wide CIs); hybrid low-band 100% (n=56), hybrid FN 97.6% overall / 60.9% honest — query recall replaces the low-band as the metric to watch.** No paid spend used. See `docs/tinylm.md`. No paid spend used. See `docs/tinylm.md`. Revisit only with human-labeled history (step 1–2) AND hybrid low-band <90% or FP missed on clean labels. | 3–5 days |
| 5. Package v1 | versioned `models/router-v1.json`, eval report, latency report, rollback to shell-only (`L0`) | 1–2 days | step 4 |

Total: **~2–4 days active work spread over 2–4 weeks elapsed** (shadow mode
dominates elapsed time). No step needs a GPU; the only GPU/cloud spend in the
entire plan is the optional step-4 tiny-LM training sweep (a few dollars of
spot GPU, or free-tier Colab/Kaggle), and even that artifact still infers on CPU.

### Step 3 findings (28 Nov, `data/stress-report.md`, seed 7) — GOLD-MERGE pool

Simulated 24h @ 5000 lines/h = 120,000 scored lines in wall-clock seconds,
router trained on the 102,231-line gold+clean train side (gold set +
`agent_commands`, `voice_queries`, `hard_cases`, `system_docs`,
`public_commands`; mechanical `opencode/bus/public_queries` labels retired),
eval on the 25,557-line held-out side (3,818 sessions): no session or text on
both sides. FP 435/119,629 (0.36%) — budget PASSES; FN 114/217 (52.5%),
concentrated in brief-prose queries the shell-shape rules keep in shell.
FP mass is rare single-token tldr commands (`urxvt`, `buzzphrase`) the NB
vocab misses. Calibration is sharp only at vhigh (0.998; lower bands
0.40/0.64/0.72). Caveat: only ~217 queries in the scored stream — the clean
pool is command-heavy, so FN CIs are wide. The pre-gold expanded numbers
(59.2% / FP 0.58% MISS / FN 84.8% on ~344k mechanical labels) are superseded
and kept only as a record of why mechanical labels were retired. 1–2 day
real-typing sanity still required.

## 4. Patch set vs fork (plain version), and which to use

- A **fork** = you copy the entire zsh source into your own repo and develop
  it there. You own everything forever: every upstream bugfix and security fix
  has to be merged into your copy by hand. Easy to start, expensive to keep.
- A **patch set** = you keep a small stack of diff files (your changes only)
  that apply cleanly on top of each official zsh release. When upstream
  releases a new version, you re-apply ("rebase") your small stack and run
  both upstream's tests and yours in CI. Your code stays small and visible;
  upstream does the maintenance.

**Use the patch set.** It is the path with least upstream-integration effort,
which is what the owner asked for. Keep the delta to ~5 seams: ZLE
accept-line hook, output capture, structured history sink, `ash_*` builtins,
router IPC. Everything else (router, agent loop, transcript store) lives in
external processes outside zsh. First milestone of patch work: build upstream
zsh + patches, pass upstream tests + ash tests, write structured JSONL, log
router confidence, take no agent action.

## 5. Phases beyond the router (rough estimates)

All after router v1 holds its numbers. Ordered by dependency:

1. **Structured transcript sink** (JSONL events: ts, cwd, command, exit code,
   output ref; large/binary by reference; secrets redacted per config;
   turn-by-turn, tool calls redacted at turn end). ~3–5 days. Expected easy.
2. **Config in `.zshrc`** (`ash_*` builtins for router level, agent, inference
   provider, transcript window, waterfall; project-local inheritance with
   explicit merge rules). ~2–4 days + docs.
3. **Custom agent loop + session** (built for ash, not mAGI ledger; session dir
   under `~`, e.g. `~/.local/state/ash/sessions/`; cwd always in prompt;
   unified transcript as context; agent proposes state changes, never
   silently mutates shell). ~1–2 weeks. Biggest phase after the router.
4. **Waterfall/fallbacks per level** (syntax/not-found → agent; no silent
   semantic retries; cap 2 attempts; confirm destructive/outward actions).
   ~3–5 days, mostly policy + tests.
5. **Interactive programs** (detect vim/ssh/REPL/pager; record opaque
   session: start/end, command, exit code; agent sees started/finished only).
   ~2–3 days.
6. **E2E unexpected-behaviour harness** (automated scenarios counting
   surprising behaviour; per owner note, later, don't over-invest now). ~1 week
   when scheduled.

## 6. What runs on local CPU vs what needs GPU/cloud money

- **Local CPU, no budget (all of v1):** ingestion, redaction, labeling,
  classical training (seconds), eval, bench, shadow logging, transcript sink,
  config, agent-loop dev against a remote inference provider configured in
  `.zshrc`, all tests.
- **GPU/cloud only if step 4 triggers:** fine-tuning/disilling a 10–30M-param
  head for the uncertain slice. Trainable on a few dollars of spot GPU or a
  free notebook tier; inference stays local CPU via quantized ONNX. Nothing in
  v1 requires buying hardware or a standing cloud bill.
- **Privacy boundary (unchanged):** the router never sends keystrokes
  anywhere. Only the agent's (redacted, bounded) transcript window may go to
  the configured remote provider, and `ASH_OFFLINE=1` disables even that
  (shell-only fallback).

## 7. Risks and stop rules

- FP budget missed after shadow week → stop, add rules/features or trigger the
  hybrid step; do not add agent execution on a router that fights the user.
- Latency p99 >50 ms → stop, shrink features/quantize; speculative
  per-keystroke classification is the stretch goal, Enter-time decision is the
  requirement.
- Transcript scope creep (storing full outputs verbatim) → enforce the
  bounded/by-reference policy; raw firehose helps nobody.

## History: router research and gate chronology

This section records the experiments that led to the shipped router. It is
history, not a description of the current beta. The standalone agent loop now
executes admitted proposals at L1+ with no confirmation, while the stock shell
hooks remain observability-only. See `README.md` and `docs/agent-loop.md`.

The first corpus was widened well beyond voice: agent tool calls, opencode user,
assistant and tool text, bus traffic, briefs, man pages, public English prose and
command datasets. That produced roughly 344k lines, but most of it was not
user-typed input. Six parallel labellers went through 3,300 lines and kept only
260 real queries and 172 real commands; 2,482 lines were excluded as assistant
prose, logs, stage dialogue and generated text.

Retrained on the 3,300-line gold set plus clean corpora (128k lines, disjoint
seed 7):

- Hybrid held-out accuracy 99.66%.
- False positives: held-out 0.25%, 2,000-line command probe 0.30%, 24h
  simulated stress 0.36%, all under the 0.5% budget.
- Latency p99: 0.04 ms classical, about 5 ms with the tiny head, against the
  50 ms ceiling. All six model families cleared latency. On that command-heavy
  eval, char-CNN and TF-IDF SVC also cleared standalone false positives, but
  with 89% and 41% false negatives respectively. The hybrid remained the choice.
- At that merge the suite had 46 tests; the ONNX artifacts were committed.

Then the eval was fixed. `src/eval_v2.py` built a balanced, session-disjoint set
of 2,000 queries and 2,567 commands, plus a 2,264-command probe. It also exposed
how thin the honest query pool was: only 69 held-out real queries, so 1,931 of
the 2,000 queries were SQuAD fill. Both the full balanced numbers and the honest
69-query slice were reported.

On the balanced eval the picture changed:

- Hybrid false positives still held (0.08%, probe 0.22%), and low-band was
  perfect on the tiny low-band slice, but query recall collapsed: 97.6% false
  negatives overall, 60.9% on the honest slice. The hybrid was effectively a
  shell with a `?` escape hatch.
- The tiny head alone reached 90.3% query recall but 0.74% false positives,
  over the 0.5% budget.
- BERT/ONNX reached 99.6% accuracy with about 5 ms p99, but 0.51% to 0.55%
  false positives, borderline over budget.
- TF-IDF SVC was the only standalone head that cleared false positives on both
  eval and probe (0.16%/0.13%), with 16.9% false negatives.
- The earlier char-CNN "zero FP" result was vacuous: with a real query side it
  predicted query 0% of the time (100% false negatives).

Conclusion at that point: not calling the router finished. The false-positive
budget was satisfied structurally, but finding natural-language queries was not.
The binding failure was query recall, caused by not enough honest query labels.
Full numbers and provenance: `data/eval-v2-report.md` and `docs/tinylm.md`.

Router plus fallback was then benchmarked on false negatives, the intended
architecture. Branch `bench/router-fallback` has five variants across four
routers at `63f1b41`, with no merge to master.

Result: ship no fallback yet. The only passing high-recall combination was
TF-IDF SVC router-only: 0.16% false positives, 0.13% probe, recall 0.831 full
and 0.609 honest, p99 1.2 ms. Hybrid router-only still passed on false
positives but its recall was 0.024, a shell with a `?` escape hatch rather than
a router.

Every fallback variant missed the false-positive gate on the measured corpus:

- narrow rescue: about 1.2% to 2.0%, converting rare or unknown command
  failures into agent turns;
- any non-zero exit: about 34%, because 32% of the eval commands were tldr
  `{{ }}` templates that fail literally;
- any-error with a hard guard: about 20%;
- any-error with the agent judging side effects: the same firing rate, but with
  full context (command, exit code, stdout/stderr, cwd, transcript). The
  judgment load is real but bounded.

The benchmark could not distinguish "tool missing on this machine" from "user
meant something else", so the false-positive budget was not relaxed on corpus
data. Full numbers: `data/router-fallback-report.md` and
`docs/router-fallback.md` on that branch. The next move stayed the same: better
real typing data and a double-pass over the uncertainty queue, not another
architecture tweak.

The combo that shipped in v0.1.1-beta is hybrid + CNN: eval false positives
0.36%, probe false positives 0.41%, eval recall 86.55%, honest recall 69.88%,
p99 0.04 ms classical and about 5 ms with the tiny head. These are the numbers
in `docs/release-beta.md`, not the earlier research figures above. The full
suite now has 154 tests (115 at the time of the launch film, 46 at the early
merge).
