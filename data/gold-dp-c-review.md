# gold-dp-c review — blind second pass, shard A

Annotator: gold-dp-c. Input: `data/gold-dp-in-a.jsonl` (772 lines).
Method: read `LABELING.md` only; labelled every line from scratch without
opening `data/gold_labels.jsonl` or any `gold-*-review.md`. Shell shape wins
→ command; unmistakable NL request/question with no shell syntax → query;
terse fragments and statements with no actionable request → mixed; non-English
→ out_of_scope; anything not user-typed (assistant prose, bus logs, brief
text, stage dialogue, media/ambient transcription) → excluded. Doubt between
query and mixed resolved to mixed (fast-path bias). No subagents used.

## Counts (n=772)

| label | n |
|---|---|
| command | 37 |
| query | 50 |
| mixed | 33 |
| out_of_scope | 0 |
| excluded | 652 |

By source:

| source | command | query | mixed | excluded |
|---|---|---|---|---|
| opencode-user (70) | 0 | 40 | 22 | 8 |
| opencode-assistant (165) | 0 | 0 | 0 | 165 |
| orch-bus (104) | 0 | 0 | 0 | 104 |
| orch-brief (23) | 0 | 0 | 0 | 23 |
| public-shakespeare (222) | 0 | 0 | 0 | 222 |
| voice (145) | 0 | 4 | 11 | 130 |
| adversarial cmd-looks-like-query (17) | 17 | 0 | 0 | 0 |
| adversarial query-looks-like-cmd (6) | 0 | 6 | 0 | 0 |
| agent-opencode (20) | 20 | 0 | 0 | 0 |

Notes recorded on 33 lines (all genuinely ambiguous calls carry a `notes`
field; the rest are empty).

Policy calls for the owner to confirm:
- `out_of_scope` is 0. The only non-English text in the shard (e.g. Hindi
  WhatsApp mirrors on `bus:wa-dm`, Hindi-mixed bus notes) sits in orch-bus
  log mirrors, which went to `excluded` as non-user-typed logs rather than
  `out_of_scope`. Training effect is identical (neither trains nor scores),
  but audit bucketing differs.
- 8 opencode-user lines went to `excluded`: 7 are `voice-health` /
  `voice-digest` system log lines wearing the opencode-user source, 1 is
  pasted marketing-style prose (line 146), none plausibly typed as prompts.
- voice: only 15/145 kept as query/mixed (clear dictated commands such as
  "Create a new note for today.", direct questions, test phrases, minimal
  replies); the rest reads as media narration, lyrics, interviews, game
  speech, or word salad → excluded as non-agent-directed audio.

## Uncertainty queue (human to decide)

1. Line 139 (opencode-user, labelled query): pasted ECONNRESET error log +
   "is everything okay". Query (agent-directed, answers the error) or
   excluded (mostly tool output)?
2. Line 146 (opencode-user, labelled excluded): polished product-positioning
   prose. Excluded (pasted/generated copy) or mixed (user-authored statement)?
3. Line 5 (mixed): "You did not hvae =to sign off as the orchesstrator lol".
   Mixed (feedback, no request) or query (implicit correction request)?
4. Line 7 (mixed): garbled third-person Jyoti instruction. Mixed or query?
5. Line 39 (mixed): "reap windows not being used including the plan and
   questions". Mixed or query (terse but actionable instruction)?
6. Line 137 (mixed): "good night." Mixed (user-typed farewell) or excluded
   (chit-chat policy — should farewells route at all)?
7. Line 148 (mixed): garbled speaker/prank statement. Mixed or excluded?
8. Lines 586, 605 (voice, mixed): "See you later, bye bye." / "Have a good
   week." User sign-offs to the agent or media outros (excluded)?
9. Line 649 (voice, mixed): "What? What is it? ..." Confusion directed at
   the agent or ambient speech (excluded)?
10. Line 650 (voice, mixed): "What volunteers should have." Truncated
    question to the agent or fragment of background speech?
11. Line 651 (voice, query): "What do you want me to do?" Agent-directed
    question or background dialogue (excluded)?
12. Line 669 (voice, query): "If you have no problem, clean it." Dictated
    command or background speech (excluded)?
13. Line 664 (voice, mixed): "Load testing voice input". Test phrase
    (mixed) or non-input noise (excluded)?
14. Lines 676, 691, 714 (voice, mixed): "It was okay." / "I don't know." /
    "I don't know why." Minimal replies to the agent or ambient fragments?
