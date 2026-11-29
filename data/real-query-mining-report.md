# Real query mining — 29 Nov 2026

Owner authorized local mining of shell history and voice transcripts for more genuine
query labels. Nothing left the machine. All text passed through `src/redact.py` before
being written.

## Sources

- `~/.bash_history` — 166 command lines, 58 mixed, 6 lines labelled `query`.
- `~/Desktop/notes/Journal/**/*.voice.jsonl` — 13 files, all sessions on 29 Nov.
  English lines (`lang` starts with `en`) labelled `query` by `LABELING.md`: 593 raw,
  93 after dedupe against every existing `data/*.jsonl` corpus and length filter.
- `~/.local/state/voice/transcripts/*.jsonl` is already ingested as
  `data/voice_queries.jsonl` (5,870 lines), so it was not re-added.

## What was written

`data/real-query-labels.jsonl` — 93 redacted lines, all `tier=low` in `notes`:
conversational English fragments, much of it background audio or music lyrics.

**High-confidence tier: 0 lines.** A high-confidence line needed `lid_p >= 0.8` and an
unambiguous request form (`please`, `can you`, `i want/need`, `show me`, `tell me`,
`help me`, `explain`, `how do i`, `what is`, `why is`, `where is`, `find/check/run/start/stop/make/create`). None qualified. An earlier looser rule produced
four lines that were clearly lyrics, so it was tightened and those were discarded.

All six shell-history `query` candidates were already present in the existing corpora
(`ping www.google.com`, `which alsa-info.sh`, `fwupdmgr get-bios-setting LidSensor`,
`which opencode`, `which uv`), so mining added nothing new there.

## Conclusion

Local mining did not produce a usable new supply of honest English query labels. The
93 low-tier lines are audit data only and must not be added to the training pool or the
eval query side: they would inflate the query count with fragments and lyrics, not with
lines a person would type at an agent prompt.

The binding failure remains unchanged: honest query recall is 0.3913 on 69 lines, and
the only credible fix is a larger set of genuine, request-shaped labels — captured
from real agent interactions rather than scraped from background audio.

No merges. Branch only: `data/real-query-labels.jsonl` plus the miner script.

## Controlled eval with the low tier forced in

Ran `src/eval_v2_mined.py`, which adds all 93 mined lines to the honest query side.
Honest query count rose from 69 to 162, but that is inflation, not new signal:
the same gates were unchanged or slightly worse (hashLR FN 0.1025, skl_svc FN
0.173, CNN still vacuous at FN 1.0). The run stalled in the long stress stage
and was stopped after the gate results were captured; no SUMMARY line, so these
are partial numbers only.

Conclusion unchanged: the low tier must not be used for training. No regression
was demonstrated, but no improvement was either — it only inflates the query
count with background speech.

## Owner-prompt corpus (the actual definition)

Owner corrected the framing on 29 Nov: every line typed into an agent prompt is a query
by definition, even when it contains a command or code. The old `opencode_queries.jsonl`
mixed user, assistant and tool text and was retired wholesale — that discarded the only
unambiguous source.

`src/mine_opencode_prompts.py` reads `session_message WHERE type='user'` from the local
`opencode.db` and labels by source: **1,687 English query lines** plus 4 `out_of_scope`
non-Latin lines, redacted, deduped, session-tagged. No shell-shape relabeling.

A gates-only eval including this corpus expanded the honest query side from 69 to 1,798
lines and exposed the real gap: hybrid recall ≈ 0.19, tiny ≈ 0.62, all FP still under
budget. See `data/eval-v2-owner-report.md`. This is the first usable new supply of
genuine query labels; the 93 low-tier voice lines remain audit-only.
