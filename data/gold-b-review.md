# gold-b review — opencode tool/assistant prose, shard 1 (mod 1)

Annotator: `gold-b`. Source file: `data/opencode_queries.jsonl`.
Selection: file order, keep iff `sha256(source|session|text) % 6 == 1`, first 500.
Scanned file lines 0–3062 (user + assistant region; tool lines start later in file
order, so this shard covers no `opencode-tool` lines).
Output: `data/gold-b-labels.jsonl` (500 lines, schema-validated).

## Counts by source/label (new)

| source | query | mixed | command | out_of_scope | excluded | total |
|---|---|---|---|---|---|---|
| opencode-user | 72 | 48 | 0 | 0 | 15 | 135 |
| opencode-assistant | 0 | 0 | 0 | 5 | 360 | 365 |
| total | 72 | 48 | 0 | 5 | 375 | 500 |

Old (mechanical) labels for the same 500:
opencode-user 115 query / 20 mixed; opencode-assistant 341 query / 20 mixed / 4 out_of_scope.

## Old → new change list (407 lines)

- assistant query → excluded: 340 — generated prose/status narration, never user-typed
  (e.g. "Now let me check the repo structure…", "PR #354 MERGED ✅ …", "Waiting for poll #18.").
- assistant mixed → excluded: 20 — section headers/fragments of generated prose
  ("Verification:", "Done:", "Status:", "Caveats", "Cleanup").
- assistant query → out_of_scope: 1 — Hindi line old-labeled query
  ("Kamai mahine ke ₹45,000 tak…", file line 1499); English-only router.
- assistant out_of_scope kept: 4 (Devanagari table rows, "9 घंटे" line, Chinese OTP line).
- user query → mixed: 31 — fragments, state reports, chatter without actionable intent
  (e.g. "live numbers not working", "it still looks the same", "rule of thumb hehe",
  "The group name is switch tech", "you are the orchestrator broooo").
- user query → excluded: 12 — sweeper/status lines and pasted logs in the user channel
  (2× voice-digest, 8× voice-health/orch-doctor PROBLEM, 1× ECONNRESET retry log).
- user mixed → excluded: 3 — UI/markup scraps ("GitHub ↗", "Developer tools for", "• trie").
- user query → mixed: 1 declarative third-party prose ("Code is increasingly written by agents…").

No `command` labels: the queries file is pre-split to non-shell shapes and nothing
selected was shell-shaped (nearest miss, assistant line 1133
"orchestrator down # closes managed windows only", went `excluded` on provenance).
No sigils in shard (all `sigil: null`). level_hint: query→L1, mixed→L2+confirm,
excluded/out_of_scope→null.

## Uncertainty queue (for owner / merge agent)

1. `numbers yui is still claude which has hit usage limits` (user, kept query) —
   status statement implying "use something else"; could be mixed.
2. `no pr for my operonal workflow babe` (user, kept query) — policy fragment; kept as
   instruction, but terse enough for mixed.
3. Task-dispatch lines kept query (`website-revamp: …`, `hmi-hw-fix: READY FOR FLASH: …`,
   `REPORT: one line per PR …`) — read as user instructions; if they are forwarded
   agent reports, `excluded` could apply.
4. ECONNRESET retry dump (user → excluded): if user pasted it as an implicit "fix this",
   hard-cases convention would say mixed (pasted stderr). Chose excluded (log, no request).
5. `GitHub ↗` / `Developer tools for` / `• trie` (user → excluded): UI/markup scraps;
   could be mixed one-word fragments instead.
6. `Code is increasingly written by agents…` site copy (user → mixed): third-party prose
   with no request; borderline excluded.
7. Assistant lines shaped like requests (`Run the counts for the Nov 5 IST window…`,
   `orchestrator down # closes…`) → excluded on provenance over shape, per brief.
   A shape-based consumer would call these query/command — this is the intended
   provenance-vs-shape disagreement for the merge agent to see.
8. voice-health/orch-doctor/voice-digest lines in the user channel → excluded as sweeper
   text; if the owner typed/pasted any of them as genuine diagnostics, they are mixed.
9. This shard covers only user+assistant lines (file order + mod-1 hit 500 before the
   tool region). Merge agent should check tool-line coverage across all six shards.
