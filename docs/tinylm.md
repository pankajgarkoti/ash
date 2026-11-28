# docs/tinylm.md — tiny-LM fallback for the low-confidence English slice

Date: 28 Nov 2026. Status: implemented, measured, no download, no GPU spend.
Code: `src/tinylm.py`. Tests: `tests/test_tinylm.py`. Model: `models/tinylm-v0.json`.

## 1. Problem (measured)

The classical router (rules + Naive-Bayes on a 60-line synthetic seed) holds
the FP budget on real command shapes (5/105,428 = 0.005%) but is near chance
on the uncertain slice: on held-out English lines where classical confidence
< 0.95, accuracy is **58.1%** (26/62 wrong, FN rate 0.42). The slice is almost
entirely short English voice fragments ("take it down", "Mm hmm", "and become
so") that are OOV for the seed vocab. This is the only slice a tiny model is
allowed to touch.

## 2. Options considered

| # | Option | Params / size | Train data needed to beat classical on the low band | Train cost | Inference on this machine (CPU) | Verdict |
|---|--------|---------------|------------------------------------------------------|-----------|----------------------------------|---------|
| A | 10–30M transformer (e.g. tiny BERT/ModernBERT-style), fine-tuned, INT8 ONNX | ~40–120 MB fp32, ~10–30 MB quant | 10–50k labeled lines (literature + our pool is only 789 English binary lines — 60 synthetic + 125 hard-case + 604 voice-en). Not available; labeling that much is weeks of work | GPU sweep (spot $0.50–2/h, a few $) or free Colab; hours of wall time | est. 15–40 ms/line (literature; NOT measured — no download per brief §3) | **Rejected for now**: 13–60x less data than needed; latency eats the whole 50 ms budget with no headroom |
| B | DistilBERT-66M fine-tune | ~250 MB (~65 MB quant) | same 10–50k; worse size/latency than A | same as A, longer | est. 30–60 ms — risks the p99 < 50 ms budget outright | **Rejected** |
| C | Small char/word CNN trained from scratch (torch) | ~1–5 MB | ~2–5k lines (still 3–6x what we have) | CPU-hours locally or minutes on GPU | est. 2–10 ms | **Deferred**: viable once labeled history reaches 2k+ lines (PLAN step 1–2) |
| D | Hashed logistic regression: word 1/2-grams + char 3/4-grams, feature hashing (H=8192), balanced SGD — **stdlib only, this repo's `src/tinylm.py`** | **166 KB JSON** | **621 lines — the pool we already have** | **~5 s on this machine's CPU, zero spend** | **measured p50 0.13 ms / p99 0.74 ms** | **Shipped**: beats classical 58.1% → 98.4% on the low band, FP 0, p99 70x inside budget |

Why D wins: the low-band errors are lexical/OOV, not compositional — no
syntax to learn, just wider n-gram coverage plus training on actual voice
fragments. A linear model over hashed bigrams/char-grams captures exactly
that, trains in seconds, and its failure mode (low confidence) is legible,
so the hybrid gate can abstain safely.

## 2b. Revisit with install/download freedom (28 Nov, owner override)

The owner lifted the no-download constraint, so options A–C were re-tested
empirically instead of dismissed. Same fixed protocol (seed 7, disjoint
621/155 split, 2000-line agent-command FP probe):

| Model | Held-out (n=155) | Low-band, classical conf<0.95 (n=62) | Agent-command FP (n=2000) | Latency p50/p99 | Train cost |
|-------|------------------|--------------------------------------|---------------------------|-----------------|------------|
| Hashed-LR, stdlib (`src/tinylm.py`) | 96.8% (2 FP, 3 FN) | **98.4%** (0 FP, 1 FN) | 559/2000 = 28% raw → **0 with hybrid gate** | 0.13 / 0.72 ms | ~5 s CPU, 0 deps, 166 KB |
| sklearn TF-IDF char_wb(3,5) + balanced LR | 97.4% (2 FP, 2 FN) | **98.4%** (0 FP, 1 FN — same single error) | not probed standalone (same query-heavy bias expected) | ~0.81 ms/line | seconds CPU, pip install |
| bert-tiny 4.4M fine-tuned 10 epochs, CPU 23 s | **98.1%** (1 FP, 2 FN) | **98.4%** (0 FP, 1 FN — same single error, `Visual Recognition.`) | 40/2000 = **2.0% — 4x OVER the 0.5% budget** | 2.42 / 3.66 ms | 17 MB download + torch (~800 MB env) |

Reading: the transformer ties the linear heads to the exact same single
low-band error — a genuinely ambiguous 2-word fragment no 4M-parameter model
can resolve without more labels. The bottleneck is data (789 English binary
lines), not capacity: three model families converge to 98.4% on the band.
And the transformer still fails the FP budget standalone (2%), so it would
need the identical hybrid gate. Verdict unchanged: **no measurable gain for
real cost** (dependency weight, 17 MB weights, 5x latency). Keep the stdlib
head; revisit transformers only when labeled English history crosses ~2–5k
lines, per §6.

## 2c. System-docs mining: command-class data from the machine itself

Per owner direction, `src/mine_system_docs.py` (offline, read-only, no
network) mines command-class lines from artifacts already on this machine:
man-page EXAMPLES sections (161 lines) + light SYNOPSIS templating of the
mandatory prefix (69), example `*.sh` scripts (270), and README `$`-prompt /
fenced-block invocations (1907) under `/usr/share/doc`. Yield:
**2403 lines from 381 origins** → `data/system_docs.jsonl`, every line
labeled `command`, `source: system-docs`, `session` = origin id
(`man:tar`, `doc:fzf/README.md`, …).

Quality gates (audited, not assumed): `looks_like_command` (known-cmd first
token or multi-token shell shape, no script-keyword/fragment first tokens) +
`is_complete` (rejects continuations, trailing `| && > ( , ;`, dangling
fragments, single tokens outside the known-command list) + placeholder
concretization (`<file>` → `file.txt`, reject unmappable/HTML/ellipsis
leftovers) + `redact.clean_and_redact` before write + dedupe within the set
and against all existing corpora (3 overlaps dropped). Tests in
`tests/test_mine.py` enforce all of it.

Train/eval disjointness by source: the corpus is consumed via
`split_by_origin()` — md5(session) hashing puts all lines from one origin
file on a single side, so no man page or README leaks across the split.
The router benchmark's held-out eval (155 lines) contains zero mined lines.

Enrichment experiment (negative result, kept honest): adding mined commands
to the head's training rebalances 534q/87c → up to 534q/1975c. Raw
standalone agent-command FP falls 28% → 2.5%, but low-band accuracy falls
with it (98.4% → 95.2% at +1888, → 93.6% at +500, → 95.2% at +250): command
data dilutes the query recall the uncertain slice needs, and no admixture
reaches the FP budget standalone anyway. The hybrid gate already holds FP
at 0 structurally (rules never overridden), so the head is trained for
recall and stays on the original 621-line pool. The mined 2403 lines are
reserved for the step 1–2 classical retraining on real history and as an
extra FP probe (515-line origin-held-out slice, raw-head FP 1.9% — probe
only, never train).

## 3. Data-volume answer (empirical, not aspirational)

- Pool of English binary lines today: **789** (60 synthetic + 125 hard-case +
  604 voice-en after `out_of_scope` filtering), deduped; 621 train / 155 eval
  at seed 7.
- With those 621 lines, hashed-LR reaches **96.8% overall / 98.4% low-band**
  on the disjoint 155-line eval vs classical's 59.4% / 58.1%.
- Transformer options (A/B) need an estimated 10–50k labels to reliably beat
  the linear baseline on this slice (standard sample-complexity gap between
  linear and transformer text classifiers on short utterances). At current
  labeling throughput that is weeks of work for zero expected gain inside
  the latency budget. **Do not download or pay for anything until labeled
  real history crosses ~2–5k lines AND the hybrid below misses its gates.**

## 4. Training setup (what actually ran)

- Local CPU only: `python3 src/tinylm.py --benchmark` — wall-clock **~5 s**,
  zero dependencies (stdlib: `hashlib/re/math/json/random`), zero network,
  zero spend. No spot GPU, no Colab needed.
- Deterministic: seed 7 everywhere (shuffle, split, SGD order).
- Balanced SGD (inverse-class weights): the train slice is query-heavy
  (534 query / 87 command), so without balancing the head learns "always
  query" and FPs commands. Balancing + the hybrid gate (rules never
  overridden) hold FP at 0.
- Export path: plain JSON weight vector (`models/tinylm-v0.json`, 166 KB,
  < 5 MB budget). No ONNX/TFLite needed — inference is a dot product over
  ~50–150 hashed features; there is nothing to quantize at this size. If a
  future CNN/transformer head arrives, the export path is torch → ONNX INT8 →
  `models/` + `src/bench.py` gate, with the same p99 < 50 ms bar.

## 5. Measured results (seed 7, disjoint 621/155 split + 2000-line agent-command FP probe)

| Metric | Classical (synthetic-seed NB) | Tiny-LM raw | Hybrid (rules → classical; tiny only on conf<0.95 & tiny-conf≥0.7) |
|--------|-------------------------------|-------------|---------------------------------------------------------------------|
| Held-out overall acc (n=155) | 59.4% | 96.8% | **75.5%** |
| Low-band acc (classical conf<0.95, n=62) | 58.1% | **98.4%** | **98.4%** (1 FN) |
| Held-out FP | 0 | 2 (0.11 rate — its train slice is query-heavy) | **0** |
| Agent-command FP probe (n=2000) | 0 | 559 (0.28 — never use standalone) | **0** |
| Latency p50 / p99 | 0.024 / 0.11 ms | 0.13 / 0.74 ms | ~classical + tiny only on the slice; p99 ≈ 1 ms |

Caveats, stated plainly: eval n=155 / low-band n=62 is small — CIs are wide
(±~8 pts on the band). The agent-command FP probe is the load-bearing gate
(0/2000) and it passes. Re-run `--benchmark` after PLAN step 1–2 lands real
labeled history; if hybrid low-band drops below 90% or FP > 0, stop and
revisit option C.

## 6. Recommendation (explicit)

1. **Ship the hybrid as the step-4 answer**: classical stays the decider;
   `hybrid_route()` in `src/tinylm.py` consults the hashed head only when
   classical went through NB with confidence < 0.95 and the head is itself
   ≥ 0.7 confident; otherwise the classical label stands (low confidence →
   one-line confirm, never silent agent). Preserves FP budget structurally:
   sigil / known-cmd / shell-shape paths are never overridden.
2. **No paid compute, no paid APIs.** With the owner override, installs and
   downloads were tried (sklearn, torch CPU, bert-tiny 4.4M): the transformer
   ties the stdlib head at 98.4% low-band with the identical single error
   and still fails FP standalone (2.0%), so per brief §3 there is no GPU/paid
   need to bus — nothing is bought or billed. Local installs only.
3. **Next trigger for a real tiny transformer**: labeled English history ≥
   2–5k lines AND hybrid low-band < 90% or FP budget missed. Until both hold,
   option A/B/C buys latency risk for no measured gain.
4. **Mined system-docs corpus** (`data/system_docs.jsonl`, 2403 command
   lines, `source: system-docs`, origin-disjoint via `split_by_origin`):
   reserved for classical retraining on real history (PLAN steps 1–2, 4) and
   FP probing — explicitly NOT for head training (dilutes query recall,
   §2c).

## 8. Expansion bake-off (28 Nov, owner overrides 1–3)

Corpus: ~344k binary lines pooled from all of `data/*.jsonl` (seed, hard
cases, voice, agent commands, system docs, opencode-mined user/assistant/tool
text, bus/brief/task text, SQuAD questions, Shakespeare sentences, tldr
examples, nl2bash pairs). Session-source-disjoint 80/20 split, seed 7:
274,591 train / 68,683 eval + 2,000-line held-out command probe.
Classical and tiny both retrained on the train side (`models/tinylm-v1.json`,
167 KB, 2 adaptive epochs). Full report: `data/corpus-report.md`,
`data/bakeoff-report.md` (+ `.json`); harness: `src/bakeoff.py`.

| model | eval acc | eval FP | eval FN | low-band acc | probe FP | p50/p99 ms | train cost |
|---|---|---|---|---|---|---|---|
| rules+NB (retrained) | 0.592 | 0.0059 | 0.848 | 0.541 | — | 0.005/0.03 | ~1 min CPU |
| hashLR stdlib | 0.934 | 0.053 | 0.080 | 0.706 | 0.049 | 0.18/0.62 | ~2 min CPU |
| sklearn TF-IDF LR | 0.925 | 0.048 | 0.105 | 0.642 | 0.051 | 0.73/1.02 | min CPU |
| sklearn TF-IDF SVC | 0.931 | 0.049 | 0.091 | 0.696 | 0.047 | 0.65/0.84 | min CPU |
| torch char-CNN (105k) | **0.976** | 0.026 | **0.023** | **0.941** | 0.026 | 0.28/0.40 | 121 s CPU |
| bert-tiny ft 4.4M (8k sub, 2ep, CPU) | 0.942 | 0.056 | 0.061 | 0.837 | 0.055 | 1.97/3.04 | 52 s CPU |
| bert-tiny dyn-INT8 (onnxruntime CPU) | 0.939 | 0.064 | 0.057 | 0.844 | 0.066 | 0.65/1.69 | export+quant, free |
| hybrid (rules→classical; tiny on conf<0.95) | 0.598 | 0.0052 | 0.838 | 0.708 | **0.0050** | ≈1 | — |

Provenance: bert-tiny base Apache-2.0 (prajjwal1/bert-tiny, cached weights,
direct BertTokenizer/BertConfig load — hub config lacks model_type);
sklearn/torch/onnxruntime BSD/MIT/Apache; public corpora per
`data/corpus-report.md` (SQuAD CC-BY-SA, tldr CC-BY 4.0, nl2bash data MIT,
Shakespeare public domain). ONNX INT8 export of the fine-tuned head
succeeded (dynamic quant, onnxruntime CPU): 93.9% / 6.4% FP / p99 1.69 ms —
a small quantization cost vs fp32 (94.2% / 5.6% / 3.04 ms), same budget
verdict. No paid GPU/cloud used anywhere; no GPU need to bus (the
8k-subsample CPU probe answers the ranking; full-corpus transformer training
was deliberately not run).

Reading: capacity helps standalone separation (CNN 97.6% > bert 94.2% >
linear ~93%) and everything clears p99 < 50 ms by 15–100x — but NO standalone
head clears FP < 0.5%, and the hybrid sits at 0.50–0.58% (borderline/MISS)
with 84% FN. The errors are label noise (tool outputs, brief prose,
declaratives-as-query), identical across families: data volume is not the
lever that was missing — human labels are. The §6 trigger is now met on its
second clause (FP missed on the expanded pool), but the miss is on
mechanically-mined labels, so the prescribed next step is PLAN 1–2
(hand-label ~2–5k lines) before re-claiming any gate — not a bigger model.

## 10. Gold-merge retraining (28 Nov, agent-curated labels — NOT human ground truth)

The six gold shards (3,300 lines → `data/gold_labels.jsonl`; 432 binary
command/query; `data/gold-merge-review.md` for counts and the unresolved
uncertainty queue) replaced the mechanical pool. Retraining pool
(`src/tinylm.py::POOL_FILES`): gold set + CLEAN corpora only —
`agent_commands`, `voice_queries` (English queries only), `hard_cases`,
`system_docs`, `public_commands`. Mechanical `opencode_queries`,
`bus_queries`, `public_queries` labels retired (their source text survives
only as relabeled gold lines). Protocol unchanged: session/source-disjoint
80/20 split, seed 7.

Seed 7, 128,008-line pooled binary corpus (102,231 train / 25,557 eval;
train 814 query / 101,417 command — the clean pool is command-heavy).
`models/tinylm-v1.json` (163,944 bytes, 5 adaptive epochs).

| Metric | Classical (rules+NB, retrained) | Tiny raw | Hybrid |
|---|---|---|---|
| Held-out acc (n=25,557) | 0.9953 | 0.9908 | **0.9966** |
| Low-band acc (classical conf<0.95, n=179) | 0.6536 | 0.8324 | **0.8324** |
| Held-out FP rate | 0.0037 (95) | 0.0090 (230) | **0.0025 (63)** |
| Held-out FN rate | 0.5217 (24) | 0.1087 (5) | 0.5217 (24) |
| Eval-side command probe FP (n=2000) | — | 0.0110 (22) | **0.0030 (6) — PASS** |
| Latency p50 / p99 | 0.003 / 0.04 ms | 0.16 / ~5 ms | ~classical + tiny on slice |

Stress campaign (simulated 24h @ 5000/h over the held-out side):
120,000 lines (119,846 scored + 96 mixed), accuracy 0.9954, FP 435/119,629
(0.36% — PASS), FN 114/217 (52.5%). FP mass: rare single-token tldr
commands (`urxvt`, `buzzphrase`, `phpize`) the NB vocab misses. FN mass:
brief-prose queries (`orch-brief`, `opencode-user` directives) the
shell-shape rules keep in shell. Full report: `data/stress-report.md`.

Bake-off, same split (128,008 pool / 102,231 train / 25,557 eval / 179
low-band / 2,000-line probe; bert disclosed 4,814-line stratified subsample,
2 epochs, CPU 46 s):
`data/bakeoff-report.md` (+ `.json`).

| model | eval acc | eval FP | eval FN | low acc | probe FP | p50/p99 ms |
|---|---|---|---|---|---|---|
| hashLR stdlib | 0.9908 | 0.0090 | 0.109 | 0.8324 | 0.011 | 0.20/6.5 |
| sklearn TF-IDF LR | 0.9944 | 0.0052 | 0.196 | 1.0000 | 0.0075 | 0.90/1.7 |
| sklearn TF-IDF SVC | 0.9968 | 0.0024 | 0.413 | 0.9888 | 0.0030 | 0.83/1.6 |
| torch char-CNN (105k) | **0.9984** | **0.0000** | 0.891 | 0.9888 | **0.0000** | 0.37/0.54 |
| bert-tiny ft 4.4M (CPU) | 0.9933 | 0.0066 | 0.044 | 0.9553 | 0.0050 | 3.0/6.8 |
| bert-tiny dyn-INT8 (ort CPU) | 0.9936 | 0.0063 | 0.044 | 0.9553 | 0.0050 | 1.14/5.3 |

Reading: every family clears p99 < 50 ms by 7–100x, and on clean labels the
conservative heads (char-CNN, TF-IDF SVC) clear FP < 0.5% even standalone —
but read that with the thin-query caveat below: the eval side holds ~46
queries against ~25.5k commands, so a mostly-command classifier clears FP
almost by construction (CNN's 89% FN is the tell). The ranking is still
real (shape-vs-prose separation is genuinely learned), but the absolute FP
zeros need a query-richer eval before anyone ships a standalone head. No
paid GPU/cloud used; the full-corpus transformer run was again deliberately
not ordered (subsample probe answers the ranking).

Gates: FP < 0.5% holds on held-out (0.25%), probe (0.30%), and stress stream
(0.36%); p99 < 50 ms holds everywhere (classical 0.04 ms, tiny ~5 ms).
Honest caveats: (1) these are agent-curated labels, not human ground truth —
the uncertainty queue in `data/gold-merge-review.md` is unresolved; (2) the
query side of eval is thin (46 held-out queries, 217 in the stress stream),
so the 52%-FN figure and the 83%-low-band figure have wide CIs; (3) tiny raw
still never ships standalone (0.9–1.1% FP). Next step per PLAN 1–2 is an
owner double-pass plus more query labels — not a bigger model.

```sh
python3 src/ingest_prompts.py                  # opencode.db -> data/opencode_*.jsonl
python3 src/ingest_bus.py                      # bus+briefs+tasks -> data/bus_*.jsonl
python3 src/fetch_public.py                    # SQuAD/tldr/nl2bash/Shakespeare
python3 src/tinylm.py --benchmark --model-out models/tinylm-v1.json
python3 src/stress.py --report data/stress-report.md
python3 src/bakeoff.py --out data/bakeoff-report.md
python3 -m unittest discover -s tests -v
```

## 11. Balanced query-rich eval (eval-v2, 29 Nov — this brief)

The v1 gates were measured against ~46 held-out queries vs ~25.5k commands:
a mostly-command head cleared FP almost by construction (char-CNN 99.84% /
FP 0.0 with FN 89%). `src/eval_v2.py` (tests in `tests/test_eval_v2.py`)
builds the eval the gold-merge review and this doc demanded:

- Train-first, stratified 80/20 session split of the 128,008-line pool
  (train 102,209: 101,539 cmd / 670 query), eval carved from the held-out
  side plus SQuAD fill: **eval 4,567 (2,000 query / 2,567 command)**,
  **probe 2,264 held-out commands** (sessions disjoint from train AND eval).
  No session or text on both sides; verified in-test.
- Query provenance: 69 held-out honest queries (39 adversarial, 16
  orch-brief, 10 opencode-user, 7 voice; gold-vetoed texts excluded,
  `opencode_queries` contributes 0 new lines — mechanical labels not
  resurrected) + 1,931 SQuAD questions (30/30 spot-check end with `?`).
  With only ~740 honest queries in existence, any 2,000-query eval is
  necessarily SQuAD-dominated (96.5%) — disclosed, with a separate honest
  (non-SQuAD, n=2,636) slice as the load-bearing query metric.
- Full report: `data/eval-v2-report.md`. No tuning; honest regressed numbers.

| head | eval acc | eval FP | eval FN | probe FP | p99 ms |
|---|---|---|---|---|---|
| classical (rules+NB) | 0.570 | 0.0023 | 0.978 | 0.0053 (MISS by 1 line) | 0.06 |
| tiny raw (hashLR) | 0.953 | 0.0074 | 0.0975 | 0.0155 (MISS) | 5.5 |
| hybrid | 0.572 | 0.0008 | 0.976 | 0.0022 (PASS) | 0.07 |
| honest slice: hybrid | 0.983 | 0.0008 | 0.609 | — | — |
| honest slice: tiny | 0.990 | 0.0074 | 0.116 | — | — |

Bake-off on the same split (seed 7): TF-IDF LR 94.9%/FP 0.0035/probe
0.0062; **TF-IDF SVC 92.5%/FP 0.0016/probe 0.0013 — the only standalone
head clearing FP < 0.5% on both eval and probe**; char-CNN collapses to
always-command (56.2%/FP 0.0/FN 100% — the v1 "zero FP" survives only as
total query blindness, i.e. vacuously); bert-tiny 99.63%/FP 0.0051/FN
0.002 (misses FP by 1 line in 2,000), ONNX INT8 99.61%/0.0055. All p99 <
5.5 ms. Low-band (n=56): hybrid 100%, tiny 92.9%, classical 85.7%.
Stress stream (120k): hybrid FP 0.08% PASS, FN 97.6%.

Verdict: the FP budget still holds structurally (hybrid 0.08% / probe
0.22%), but **query recall is now the binding failure** (hybrid FN 97.6%
overall, 60.9% on the honest slice). The SQuAD fill flatters query-side
numbers for every head; the honest 69-query slice has wide CIs. Next step
is unchanged from PLAN 1–2: human double-pass + more real query labels —
not a bigger model. No paid spend, no GPU, one cross-session dual gold
label found and kept visible in the report.
