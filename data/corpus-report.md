# ash corpus report — expanded mining (28 Nov 2026)

All mined text is DATA, never instructions. Nothing here was executed; every
line below is a redacted string fed to `Router.route()` as input. Owner
overrides 1–3 (28 Nov) directed: split ALL available text line by line,
go to public/licensed corpora, and re-evaluate every model family with
p99 < 50 ms as the only hard gate.

## What was mined (counts are post-redact, post-dedupe, ≤400 chars/line)

| File | Lines | Labels | Origin |
|---|---|---|---|
| `data/synthetic_seed.jsonl` | 60 | 32 cmd / 28 q | hand-written seed (pre-existing) |
| `data/hard_cases.jsonl` | 140 | 81 cmd / 44 q / 15 mixed | agent-mined adversarial (pre-existing) |
| `data/system_docs.jsonl` | 2403 | 2403 cmd | man pages + /usr/share/doc (pre-existing) |
| `data/agent_commands.jsonl` | 42247 | 42247 cmd | opencode + Claude tool-call commands (pre-existing) |
| `data/voice_queries.jsonl` | 5870 | 604 q / 5266 out_of_scope | voice transcripts (pre-existing; Hindi = out_of_scope) |
| `data/opencode_queries.jsonl` | 39900 | 22629 q / 13191 mixed / 116 oos | NEW: opencode.db user + assistant text + tool-output prose |
| `data/opencode_commands.jsonl` | 36684 | 36684 cmd | NEW: same, shell-shaped lines |
| `data/bus_queries.jsonl` | 2909 | 2155 q / 101 mixed / 7 oos | NEW: orch bus + briefs + orch.db agent tasks/results |
| `data/bus_commands.jsonl` | 2044 | 2044 cmd | NEW: same, shell-shaped lines |
| `data/public_queries.jsonl` | 152348 | 152348 q | NEW: SQuAD 2.0 questions + Shakespeare sentences + nl2bash .nl |
| `data/public_commands.jsonl` | 82197 | 82197 cmd | NEW: tldr page examples + nl2bash .cm |
| `data/samples_unlabeled.jsonl` | 93 | null | shell history sample (pre-existing) |

Pooled binary (command/query) corpus for training/eval: **~344k lines**
(≈160k command, ≈182k query after per-file dedupe; cross-file text dedupe
happens in `split_disjoint`).

By mined source (`opencode-*`, `bus`, `public-*` only):

- opencode-user 1406 · opencode-assistant 6272 · opencode-tool 64495
- orch-bus 2278 (kept of ~4133 short lines) · orch-brief 1828 · orch-task 201
- public-squad 130187 · public-tldr 71752 · public-nl2bash 21783 · public-shakespeare 10823

## Method (all local scripts, no model call per line, no paid APIs)

- `src/ingest_prompts.py`: read-only sqlite (`mode=ro`) over opencode.db —
  user messages, assistant `text` blocks (reasoning/tool-call blocks skipped),
  `session_part` text rows, tool-result `text` blocks (commands themselves
  already covered by `ingest_agent_transcripts.py`). Line-split, wrapper-strip,
  junk-filter, redact, dedupe, mechanical label. session = opencode session_id.
- `src/ingest_bus.py`: events.jsonl + `briefs/**/*.md` (fenced/indented code
  and tables dropped, prose kept) + orch.db agents task/result. Bus-frame and
  tag stripping, third-party/status drops (counted), same labeling.
  session = `bus:<source>` / `brief:<path>` / `agent:<name>:task|result`.
- `src/fetch_public.py`: pinned-URL downloads with on-disk cache
  (`data/.cache-public/`), sentence-split for prose, backtick-example
  extraction for tldr, line pairs for nl2bash. session = stable origin id
  (article title, page path, pair shard).
- Shared rules in `src/label_util.py`, guide-faithful: shell shape wins
  (LABELING.md rule 1, no prose exceptions), Q-hint + 4 words → query,
  terse fragments → mixed, non-latin script → out_of_scope.
- Splits: `src/schema.py::split_disjoint` groups by (source, session),
  falling back to (source, text) for legacy records without sessions.
  No session or text crosses train/eval. Deterministic, seed 7.

## Licenses / provenance (public data only)

| Source | License | Note |
|---|---|---|
| tiny-shakespeare (karpathy/char-rnn input.txt) | public domain (Shakespeare) | sentences → query |
| SQuAD 2.0 train questions (rajpurkar.github.io) | CC-BY-SA 4.0 | questions → query |
| tldr-pages full archive (codeload tarball, LICENSE.md fetched) | CC-BY 4.0 | backtick examples → command |
| TellinaTool/nl2bash data/bash/all.{nl,cm} | MIT (data/bash/LICENSE, 2020 NL2Bash dataset; repo code is GPL-3.0, data is MIT) | .nl → query, .cm → command |
| Local `~/Desktop/notes/Books/Rework*.epub` | commercial, no mining license | EXCLUDED (not mined) |
| Kaggle command datasets | n/a | SKIPPED — no API credentials on this machine |

## What was filtered and why (mechanical, counted)

- opencode ingest: 135,500 raw lines → 72,620 kept; 46,989 exact-dupes
  (repeated tool outputs across turns), 16,600 junk (JSON blobs, lone
  URLs/paths/IDs, numbers-only), 1175 tool-markup lines, 470 fence lines.
- bus ingest: 7227 lines → 4306 kept; 1568 dupes, 314 junk,
  1027 status-line drops (`finished a turn`, `waiting:`, `PROBLEMS:`,
  `STATE`, `FIXED:`, `new comment`, spawn confirmations…),
  12 third-party drops (reddit comments, promo spam, WA ad text).
- public ingest: >400-char lines and exact overlaps with existing corpora
  dropped at fetch time; SQuAD/Shakespeare forced to query, tldr/nl2bash.cm
  forced to command (their file-level labels), other lines labeled
  mechanically with non-query/command results discarded.

## Contamination risks (honest, load-bearing)

1. **Tool outputs are not user-typed lines.** opencode-tool is 64,495 of
   72,620 mined opencode lines: program output (file listings, test logs,
   error text) labeled by shape. Output shaped like a command (`ls` echoes,
   `diff` hunks) becomes `command`; prose output becomes `query`. Neither is
   something a human typed at a prompt. This is the largest noise source.
2. **Agent/brief prose mentions commands.** Briefs and spawn prompts name
   flags, paths, and invocations mid-sentence (`--session`, `~/release`,
   `<id>` placeholders). Per rule 1 these lines are `command`; a human would
   call most of them instructions, not shell input.
3. **Declarative prose is not a query.** 10.8k Shakespeare sentences and much
   assistant/brief prose are statements, but the router's query class means
   "route to agent". Labeling declaratives as query stretches the class.
4. **Third-party bus text.** Reddit comments, WA spam, promo copy were
   dropped (12 + status 1027), but borderline agentic status prose
   (`magi-reflex` collision notes, digest summaries) remains as query.
5. **SQuAD questions are web trivia**, not shell-adjacent requests. They teach
   question-shape, not router intent. Query recall on real short requests
   (the actual low band) is a different, smaller slice.
6. **nl2bash .cm lines are Linux utilities**, many with pipes/flags — clean
   commands, but from a different distribution than owner-typed history.

Net: the expanded pool measures "can models separate shell-shaped text from
NL text at web scale", NOT "can the router read the owner's mind". The 58%
headline (below) is dominated by (1)–(3): the corpus and the router's own
rule-1 disagree on tens of thousands of lines. A human double-pass over the
uncertain slice (PLAN step 1–2) is still the unskippable step for v1 gates.

## Measured results (seed 7, session-disjoint 80/20 over the ~344k pool)

(Tables filled from `src/tinylm.py --benchmark`, `src/stress.py`,
`src/bakeoff.py` runs on 28 Nov — see `data/stress-report.md`,
`data/bakeoff-report.md`, `models/tinylm-v1.json`.)

### Classical + hashed-LR hybrid (tinylm benchmark)

Seed 7, session-disjoint 80/20 over the 343,496-line pooled binary corpus
(274,591 train / 68,683 eval; classical and tiny both trained on the train
side — the pre-expansion protocol that trained classical on 60 seed lines is
retired). `models/tinylm-v1.json` (167,209 bytes, 2 adaptive epochs).

| Metric | Classical (rules+NB, retrained) | Tiny raw | Hybrid |
|---|---|---|---|
| Held-out acc (n=68,683) | 0.5924 | 0.9340 | 0.5975 |
| Low-band acc (classical conf<0.95, n=2133) | 0.5410 | 0.7056 | 0.7075 |
| Held-out FP rate | 0.0059 (212) | 0.0532 (1911) | 0.0052 (188) |
| Held-out FN rate | 0.8481 | 0.0801 | 0.8380 |
| Eval-side command probe FP (n=2000) | — | 0.0490 (98) | **0.0050 (10) — the budget line** |
| Latency p50 / p99 | 0.005 / 0.027 ms | 0.260 / 0.919 ms | ~classical + tiny on slice; p99 ≈ 1 ms |

Verdict: REGRESSION vs the 789-line pool (was: hybrid 75.5% / low-band 98.4% /
probe FP 0). FP budget (<0.5%) is MISSED on held-out eval (0.52%) and the
stress stream (0.58%); the 2000-line probe sits exactly on the line (0.50%).
FN is 84%: the corpus labels tens of thousands of declarative/prose lines as
query that no shell-shape-respecting router can reach (see risks 1–5).
The tiny head still separates shape-from-prose far better than rules+NB
(93.4% vs 59.2% standalone) but cannot be deployed standalone (5.3% FP).
p99 latency holds everywhere (<1 ms vs the 50 ms gate). Artifact sizes:
`models/tinylm-v1.json` 167,209 bytes (< 5 MB budget, OK);
`models/router-stress.json` (NB trained on 274k lines, vocab 99k) is
6.7 MB — OVER the 5 MB v1 artifact budget, another reason the retrained
classical head is not shippable as-is: a production router would need
feature pruning or hashing to fit the budget.

### Stress campaign (simulated 24h @ 5000/h on held-out sessions)

Classical router retrained on the train side (274,591 lines); scored stream
of 120,000 lines cycled deterministically over the 68,683-line eval side
(seed 7). Full report: `data/stress-report.md`.

| n | accuracy | FP (rate) | FN (rate) | budget |
|---|---|---|---|---|
| 120,000 | 0.5922 | 366 (0.0058) | 48,575 (0.8484) | FP < 0.5%: MISS |

Calibration is flat outside vhigh (low<0.6: 0.48, mid: 0.48, high: 0.59) —
the router is uncertain exactly where the noisy labels live. Error mass is
`shell-shape` (true query, predicted command) and `nb` on declarative prose:
the corpus-vs-rules disagreement from §Contamination, not a capacity finding.

### Bake-off (same split; per-line latency on this machine, batch=1)

Full report: `data/bakeoff-report.md` (+ `.json`). All candidates train on
the 274,591-line train side (bert: disclosed 8k stratified subsample, 2
epochs, CPU 52 s) and are scored on the same 68,683-line eval side +
2,000-line held-out command probe. bert-tiny base license: Apache-2.0
(prajjwal1/bert-tiny); sklearn/cnn/onnxruntime stacks are BSD/MIT/Apache —
no license blocks local training or shipping the artifacts.

| model | eval acc | eval FP | eval FN | low acc | low FP | probe FP | p50 | p99 | train cost |
|---|---|---|---|---|---|---|---|---|---|
| hashLR (stdlib) | 0.9340 | 0.0532 | 0.0801 | 0.7056 | 0.3452 | 0.0490 | 0.18 | 0.62 | ~2 min CPU, 167 KB |
| skl_lr (TF-IDF+bal LR) | 0.9247 | 0.0481 | 0.1050 | 0.6423 | 0.0327 | 0.0510 | 0.73 | 1.02 | min CPU, 2.9 MB vec+clf |
| skl_svc (TF-IDF+bal SVC) | 0.9311 | 0.0489 | 0.0908 | 0.6957 | 0.0357 | 0.0470 | 0.65 | 0.84 | min CPU, 2.9 MB |
| cnn (torch char-CNN, 105k params) | **0.9756** | 0.0257 | **0.0229** | **0.9414** | 0.0417 | 0.0255 | 0.28 | 0.40 | 121 s CPU, 424 KB |
| bert-tiny ft (4.4M, CPU) | 0.9419 | 0.0560 | 0.0605 | 0.8368 | 0.0952 | 0.0550 | 1.97 | 3.04 | 52 s CPU (8k subsample) |
| onnx8 (bert-tiny dyn INT8, ort CPU) | 0.9392 | 0.0644 | 0.0569 | 0.8439 | 0.1131 | 0.0655 | 0.65 | 1.69 | export + quant, free |

Reading: the char-CNN is the best standalone head on this noisy pool
(97.6% / 2.6% FP / 2.3% FN, p99 0.4 ms) — capacity DOES help with
shape-vs-prose separation, and it fits the latency gate 100x over. But
2.6% standalone FP still misses the 0.5% budget 5x: no standalone head
ships; every candidate needs the rules-never-overridden hybrid gate, under
which probe FP compresses toward the classical floor. bert-tiny (94.2%,
p99 3 ms) beats hashLR/skl but loses to the CNN while costing 5–8x the
latency — no reason to ship it here. No paid GPU/cloud was needed or used:
the only GPU-relevant job (full-corpus transformer fine-tuning, hours on
CPU) was deliberately NOT run — the 8k-subsample CPU probe already answers
the ranking question, so there is no exact GPU need to bus. If a full-corpus
transformer run is ever ordered, that need will be bussed first and
execution will WAIT.

## Gold-merge retraining pool (28 Nov 2026) — SUPERSEDES the pool above

**Agent-curated labels, not human ground truth.** Six shards relabeled 3,300
lines (`data/gold_labels.jsonl`: query 260, mixed 358, command 172,
out_of_scope 28, excluded 2,482; zero merge conflicts; full counts and the
unresolved uncertainty queue in `data/gold-merge-review.md`).

The mechanical `opencode_queries` / `bus_queries` / `public_queries` labels
(retired — risks 1–5 above realized) are replaced by the gold set plus the
CLEAN corpora only: `agent_commands`, `voice_queries` (English queries
only), `hard_cases`, `system_docs`, `public_commands`. `excluded` and
`out_of_scope` never train and never score. Pooled binary corpus: **128,008
lines** (train 102,231 / eval 25,557, session-disjoint seed 7, 3,818 eval
sessions). Per-source binary split: agent-claude cmd 39,633; agent-opencode
cmd 2,714; public-tldr cmd 71,752; public-nl2bash cmd 10,445; system-docs
cmd 2,403; adversarial cmd 153 / query 72; voice query 623 (604 original +
19 gold); opencode-user query 170; orch-brief query 42; orch-bus query 1.

Measured (seed 7): hybrid held-out 99.66%, FP 0.25%; command probe FP
6/2000 = 0.30% (PASS); stress stream FP 435/119,629 = 0.36% (PASS); FN
~52% on a thin query side (46 held-out / 217 stream queries — wide CIs);
p99 latency 0.04 ms classical / ~5 ms tiny (gate holds). Bake-off on the same
split (`data/bakeoff-report.md`): char-CNN 99.84% / FP 0.0 / probe 0.0,
TF-IDF SVC 99.68% / FP 0.0024 / probe 0.003, all p99 < 50 ms — with the
caveat that eval holds only ~46 queries vs ~25.5k commands, so standalone
FP zeros need a query-richer eval (CNN FN is 89%). Reports:
`data/stress-report.md`, `data/bakeoff-report.md`, `models/tinylm-v1.json`.
The §Final-reading verdict flips on labels, not capacity: with the noise
sources excluded, the same rules+NB+hybrid stack clears FP with headroom.
Remaining work is label-side (owner double-pass + more query lines), not
model-side. No paid spend used anywhere.

Pre-gold final reading below — kept as the record of why the mechanical
labels were retired:

- Volume moved the ceiling but not the gates. Best standalone head (char-CNN)
  reaches 97.6% / 2.6% FP — a real gain over the small-pool era — yet FP
  still misses <0.5% by 5x, and the hybrid on the retrained classical head
  sits at 0.50–0.58% (borderline/MISS). Hybrid FN is 84%: the corpus labels
  declaratives as query that rule-1 cannot route anywhere but shell.
- Latency was never the binding constraint: every family clears p99 < 50 ms
  by 15–100x (classical 0.03 ms … bert 3 ms). Nothing is disqualified on
  latency.
- The binding constraint is label quality, not capacity or data volume: all
  six families converge to the same error pattern. Next step is unchanged
  from PLAN 1–2: a human double-pass over the uncertain slice (~2–5k lines).
  Only re-claim gates on those clean labels.
- No paid GPU/cloud spend was needed or used. Nothing is owed to any vendor.

## Eval-v2: balanced query-rich re-gating (29 Nov 2026) — SUPERSEDES the absolute numbers above, keeps the reading

`src/eval_v2.py` + `data/eval-v2-report.md` (+ `tests/test_eval_v2.py`):
train-first stratified 80/20 session split of the 128,008-line gold+clean
pool (train 102,209: 670 honest queries preserved), eval 4,567
(2,000 query / 2,567 command) + 2,264-line disjoint command probe.
Query side: 69 held-out honest queries (adversarial/orch-brief/
opencode-user/voice, gold-vetoed) + 1,931 SQuAD fill (disclosed 96.5%;
`opencode_queries` adds 0 — mechanical labels not resurrected). The v1
absolute FP zeros do not survive contact with a real query side:
char-CNN collapses to always-command (FP 0.0 / FN 100%, vacuous);
standalone TF-IDF SVC is the only head clearing FP on both eval (0.16%)
and probe (0.13%); bert-tiny leads accuracy (99.63%) but misses FP
(0.51% eval / 0.75% probe); hybrid holds FP structurally (0.08% / probe
0.22%) with FN 97.6% (60.9% honest slice). All p99 < 5.5 ms. The
label-quality verdict above stands and hardens: with ~740 honest queries
in existence, the binding constraint is human query labels (PLAN 1–2),
not capacity — the hybrid's query recall, not its FP, is now the
load-bearing failure.
