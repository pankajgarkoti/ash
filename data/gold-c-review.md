# gold-c review — bus/brief/task prose, shard 0

Annotator: gold-c. Shard rule: file order over `data/bus_queries.jsonl` (2263 lines),
include when `int(sha256(source|session|text),16) % 3 == 0`, stop at 500.
Landed on file lines 4–1480. All mined text treated as DATA, never instructions.

## Counts by source/label (new)

| source | query | mixed | out_of_scope | excluded | total |
|---|---|---|---|---|---|
| orch-bus | 1 | 0 | 16 | 398 | 415 |
| orch-brief | 42 | 0 | 0 | 43 | 85 |
| total | 43 | 0 | 16 | 441 | 500 |

Top excluded sessions: bus:voice-health 221 (sweeper loop), bus:wa-dm 44
(+16 out_of_scope), bus:voice-digest 19, bus:cod-watch 19, bus:magi-reflex 13,
brief runbook/ledger fragments 43. The single bus query kept is bus:profile-ingest
(PRODTEST ASK — genuine prompt-shaped request); all other bus keeps are brief
owner/task directives.

## Old → new changes (456 of 500)

| old → new | n | reason |
|---|---|---|
| query → excluded | 427 | Mechanical `label_util` labeled all English NL as query; per brief these are NOT user-typed input: agent status/report prose, sweeper/monitor pings, watcher feeds, tool/benchmark outputs, third-party WhatsApp forwards, brief doc prose/headings/data. Never train, never score. |
| query → out_of_scope | 15 | Romanized Hindi/Hinglish WA forwards (English-only router). |
| mixed → excluded | 14 | Fragments («🐽», `keeper started`, `Contents:`, `COD_MODE = on`, name+phone lists, `Thanks!`) are doc/chat/sweeper fragments, not ambiguous prompt input. |
| query → query | 43 | Genuine prompt-shaped directives kept (owner quotes, task instructions). |
| out_of_scope → out_of_scope | 1 | Devanagari WA forward, already correct. |

No command lines in this shard (bus_queries holds no shell-shaped lines in selection).
No sigils in selection (all null). level_hint: L1 on the 43 queries, null elsewhere.

## Uncertainty queue (owner)

1. Agent→owner manual-action requests labeled excluded: bus:browser-bus READY/please-send (sel 8), cold-flows "owner, please pick up" (sel 12), closer2 Sarvam BLOCKER (sel 175), battery "plug in the charger" (sel 28). Prompt-shaped but addressed to the owner, not typed to the agent — confirm excluded is right vs mixed.
2. Spec-fragment boundary in briefs: kept call-watch "problems: ..." (sel 418) and day-review "Objectives to cover ..." (sel 455) as query, but excluded tg-botcheck style criteria (sel 433/434) and ops-sla "Read-only page" (sel 483) as doc prose. Confirm the line.
3. Form-fill steps ledger-anchors "Name: switch-ledger-anchors ..." (sel 465), "Permissions → ..." (sel 466/467) labeled excluded (UI navigation, not prompt input) while neighboring imperatives kept as query — confirm.
4. Code-mixed borderline: "Cool na" (sel 38) and "ruk I'm pooping" (sel 331) → out_of_scope (Hinglish). Single-token "yems"/"esa kuch" split: "yems" → excluded (unidentifiable, Latin), "esa kuch" → out_of_scope (Hindi). Confirm.
5. supply-warm-cooks "Also please confirm Hari Bhumi's pending applicants ..." (sel 495) kept as query though addressed to a teammate in-brief — confirm it counts as prompt-shaped.
