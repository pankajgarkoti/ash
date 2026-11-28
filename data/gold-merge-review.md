# gold merge review — six shards combined (28 Nov 2026)

**These are agent-curated labels, not human ground truth.** Six parallel
agents relabeled 3,300 lines under LABELING.md. No owner double-pass has
happened. Every number below inherits agent judgment; the uncertainty queue
at the end lists the calls the annotators themselves flagged. Do not claim
gates on this data without the human pass (PLAN step 1–2).

## Merge method

- Inputs: `data/gold-{a..f}-labels.jsonl` (500/500/500/500/500/800 lines).
- Dedupe key: `(source, session, text)`. First occurrence wins; contradictory
  duplicate labels would go to `data/gold_conflicts.jsonl` with no silent
  resolution.
- Validation: every record through `src/schema.py::loads` (labels include
  `excluded`, never trains/scores).
- Result: **3,300 input lines → 3,300 unique keys, 0 conflicts.**
  `data/gold_conflicts.jsonl` is empty (0 records). No resolution was needed
  because there was nothing to resolve — shards were disjoint by construction
  (hash-mod file slices), so a zero-conflict merge is expected, not a quality
  signal.

## Final counts

| label | n |
|---|---|
| query | 260 |
| mixed | 358 |
| command | 172 |
| out_of_scope | 28 |
| excluded | 2,482 |
| **total** | **3,300** |

Trainable binary (command/query) in the gold set: **432 lines**
(260 query + 172 command). Everything else (`excluded`, `out_of_scope`,
`mixed`) never trains and never scores in headline metrics.

## Per-source counts

| source | query | mixed | command | out_of_scope | excluded | total |
|---|---|---|---|---|---|---|
| opencode-user | 170 | 65 | 0 | 1 | 44 | 280 |
| opencode-assistant | 0 | 0 | 0 | 11 | 709 | 720 |
| orch-bus | 1 | 0 | 0 | 16 | 398 | 415 |
| orch-brief | 42 | 0 | 0 | 0 | 43 | 85 |
| voice | 19 | 293 | 0 | 0 | 288 | 600 |
| adversarial | 28 | 0 | 72 | 0 | 0 | 100 |
| agent-opencode | 0 | 0 | 100 | 0 | 0 | 100 |
| public-shakespeare | 0 | 0 | 0 | 0 | 1000 | 1000 |
| **total** | **260** | **358** | **172** | **28** | **2482** | **3300** |

Shard map: a = opencode user/assistant slice (mod 0); b = opencode
user/assistant slice (mod 1, no tool lines — tool-line coverage should be
checked in future shards); c = bus/brief/task; d/e = SQuAD/Shakespeare prose
(1000/1000 lines flipped query → excluded); f = English voice (600) +
hard-case/adversarial (100) + agent-opencode command controls (100).

Headline judgment: the old mechanical labels overstated query by ~10x on
mined prose (assistant narration, tool output, sweeper logs, brief doc text,
stage dialogue labeled query by file-level default). The gold set keeps 260
query lines a human could plausibly type at a prompt.

## Conflicts

None. `data/gold_conflicts.jsonl` is empty. (Disjoint shards; see above.)

## Combined uncertainty queue (from all six review files)

Owner judgment calls — kept visible, not resolved by the merge:

**gold-a** (opencode slice): idx 1 English request quoting Hindi UI strings
kept `out_of_scope` per any-non-latin rule — confirm exclude-from-train even
though intent is English. Idx 7/8/28/31/131 fragment/declarative
query↔mixed flips — confirm the mixed-vs-query line. Idx 13 ("It got it.
I mean Joe.") kept query — confirm. Idx 56 ("AGENTS.md rewritten as
workspace guide.") kept query — confirm not a log line. Idx 114
(orch-hourly-selfcheck status in user channel) kept query — confirm.
Idx 133 bare "ChainFactory" bullet → excluded — confirm. Assistant idx
252/254–257 Hindi transliterated in Latin script → excluded (script rule
misses transliteration) — owner may want a transliteration policy for
`out_of_scope`. Assistant idx 149/190/250 emoji/checkmark prose → excluded —
confirm excluded, not oos.

**gold-b** (opencode slice): status-statements kept query that could be
mixed ("numbers yui is still claude which has hit usage limits", "no pr for
my operonal workflow babe"). Task-dispatch lines (`website-revamp: …`,
`hmi-hw-fix: READY FOR FLASH: …`) kept query — if forwarded agent reports,
`excluded` could apply. ECONNRESET retry dump → excluded, though hard-cases
convention would call pasted-stderr mixed. UI scraps (`GitHub ↗`,
`Developer tools for`, `• trie`) → excluded, could be mixed fragments.
Third-party site copy ("Code is increasingly written by agents…") → mixed,
borderline excluded. Assistant request-shaped lines → excluded on provenance
over shape (intended provenance-vs-shape disagreement). Sweeper/health lines
in user channel → excluded; if owner typed any as genuine diagnostics, mixed.

**gold-c** (bus/brief): agent→owner manual-action requests (browser-bus
READY/please-send, cold-flows "owner, please pick up", closer2 Sarvam
BLOCKER, battery "plug in the charger") → excluded — confirm excluded vs
mixed. Spec-fragment boundary in briefs (kept call-watch "problems: …" and
day-review "Objectives …" as query; excluded tg-botcheck criteria and
ops-sla "Read-only page") — confirm the line. Form-fill ledger steps
→ excluded while neighboring imperatives kept query — confirm. Code-mixed
borderline ("Cool na", "ruk I'm pooping" → oos; "yems" → excluded vs
"esa kuch" → oos) — confirm. supply-warm-cooks "Also please confirm Hari
Bhumi's pending applicants …" kept query though addressed to a teammate
in-brief — confirm it counts as prompt-shaped.

**gold-d** (Shakespeare): 9 highest-risk calls if spot-checked (recommendation:
keep all excluded): "Have you an army ready, say you?", "Did you confer with
him?", "How now! what news with you?", "Where is he? call him hither.",
"Let him be apprehended.", "Tell Valeria, We are fit to bid her welcome.",
"Please you To hear Cominius speak?", "Ten the clock there.", "Who is't can
blame him?" (manually reviewed, kept excluded). No `out_of_scope` needed in
shard. Headline: file-level query defaults do not transfer to stage prose.

**gold-e** (Shakespeare): imperative-shaped stage lines ("Fill me a bowl of
wine.", "Let me have war, say I;…") kept excluded — if merge policy wants
imperative literary lines as query, say so (annotator disagrees: pollutes
query recall). 78 lines containing `?` (genuine questions, e.g. "SICINIUS:
Was ever man so proud as is this Marcius?") kept excluded — archaic,
stage-bound, not plausible prompts. Terse fragments ("All: Resolved.
resolved.", "How long is't since?") kept excluded on provenance over
terseness — no action unless merge ranks mixed above excluded. Coverage note:
zero SQuAD lines in this slice (all 500 shakespeare:tiny); sibling shards
cover SQuAD.

**gold-f** (voice/hard-cases): load-bearing call — 288/600 voice lines marked
excluded on the grounds that video/call/movie transcripts are not prompt
input. If voice transcripts count as user input (spoken, not typed), most
excluded should become mixed instead. ~8-word mixed/excluded cutoff is a
heuristic; boundary cases (idx 178, 189, 264, 482, 556–557, 562) could go
either way. Genuine-question keeps inside media sessions (idx 184, 219, 245,
438, 442, 558) are fine standalone but session context suggests non-prompt
origin. Idx 57 counting-aloud → excluded, could be mixed. Idx 351 ("I can
turn 5 through the lock") → mixed (no known-command first token). Voice text
kept verbatim (names retained) so lines join cleanly to sources; PII
redaction left to a later pass.

## Training-pool consequence

The gold set contributes only **432 binary lines**. The retraining pool is
the gold set plus the CLEAN corpora only (`agent_commands`, `voice_queries`
English-query-only, `hard_cases`, `system_docs`, `public_commands`). The old
mechanical `opencode_queries`, `bus_queries`, `public_queries` labels are
retired except as source text already covered by the gold shards. `excluded`
and `out_of_scope` never train and never score.
