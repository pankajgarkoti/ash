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

## 7. Reproduce

```sh
python3 src/tinylm.py --benchmark            # full protocol + models/tinylm-v0.json
python3 src/tinylm.py --predict "take it down" --model models/tinylm-v0.json
python3 src/mine_system_docs.py --out data/system_docs.jsonl  # command-class mining (run once)
python3 -m unittest discover -s tests -v
```
