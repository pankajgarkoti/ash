# gold-f review — English voice + hard cases + command controls

Annotator: gold-f. 800 lines: first 600 English-`query` lines of
`data/voice_queries.jsonl` (file order; 604 available), first 100 lines of
`data/hard_cases.jsonl`, first 100 lines of `data/agent_commands.jsonl`.
No sigils (`? `/`! `) occur in the selection; all `sigil: null`.
`level_hint`: query→L1, mixed→L2, command→never, excluded→null.

## Counts by source/label (new)

| source | command | query | mixed | out_of_scope | excluded | total |
|---|---|---|---|---|---|---|
| voice | 0 | 19 | 293 | 0 | 288 | 600 |
| adversarial | 72 | 28 | 0 | 0 | 0 | 100 |
| agent-opencode | 100 | 0 | 0 | 0 | 0 | 100 |
| total | 172 | 47 | 293 | 0 | 288 | 800 |

Old→new: 581 changes, all `voice` query→mixed (293) or query→excluded (288).
`adversarial` and `agent-opencode` controls: 0 changes.

## Judgment policy (voice)

- `query` — kept only for a complete natural-language question/request/
  instruction a human could plausibly type at the prompt intending the agent,
  with no shell syntax (19 kept, e.g. idx 77 "Yes, send it as a PDF to the
  supply group.", 354 "Open the Orchestrator window", 355 "Create a new note
  for today.", 82 "Can we get a picture?", 274 "What do you want me to do?").
- `mixed` — terse (roughly ≤8 words), fragment, greeting, filler, backchannel,
  exclamation, or otherwise ambiguous (rule 4/6: bias to the fast path).
  Includes mic-test chatter (353, 356, 357, 385), counting is excluded not
  mixed (see 57).
- `excluded` — longer declarative/narrative lines no one would type at a
  prompt: YouTube video-essay narration (the 2026-11-21 security-news and
  car-durability stretches, idx ~100–234), phone-call gossip/prose, movie
  dialogue, song lyrics (505–548 stretch), presenter patter, ad reads.
  Rationale: not user-typed prompt input (generated/transcript prose).
- Genuine well-formed short questions kept as `query` even where the surrounding
  session looks like media (e.g. 184, 219, 239, 245, 403, 438, 442, 558).
  Pure filler/repetition kept `mixed` regardless of length (e.g. 183).

## Old→new change list

- query→mixed (293): idx
  0–10, 12–15, 17, 19–25, 28–29, 32–34, 36–40, 42–54, 56, 58–68, 70–72, 74–76,
  78–79, 81, 83–85, 87–94, 96–99, 101, 142–143, 145, 147–148, 157–159, 161–162,
  164–165, 169–175, 177, 180–181, 183, 186, 194, 198, 200, 203–205, 217, 220, 223,
  225–226, 229, 235, 237–238, 242, 244, 249–251, 257–259, 266–270, 273, 275–279,
  281, 283, 292–293, 297, 301–302, 307, 309–311, 313–314, 316–317, 339, 341–344,
  347–353, 356–359, 361, 363, 365–367, 369, 371–372, 374–376, 378, 380, 382, 385,
  386–394, 396, 400–401, 406–407, 410, 412, 417, 420, 422, 424–425, 427–428,
  430–432, 436, 441, 444, 447–454, 456, 458–460, 462–466, 468, 471, 473, 475, 479,
  484, 487–488, 490, 492–495, 497–500, 502–503, 508, 511–514, 520, 522, 524,
  532–533, 535, 541, 543, 549–551, 554–555, 559–561, 564, 566–569, 571–574, 576,
  579–582, 584, 586, 589, 591, 597, 599.
  Reason: "terse/fragment/filler; ambiguous per rule 4/6".
- query→excluded (288): idx ranges
  11, 18, 27, 30–31, 35, 41, 57, 73, 80, 86, 100, 102–141, 144, 146, 149–156,
  160, 163, 166–168, 176, 178–179, 182, 185, 187–193, 195–197, 199, 201–202,
  206–216, 218, 221–222, 224, 227–228, 230–234, 236, 240–241, 243, 246–248,
  252–256, 260–265, 271–272, 280, 282, 284–291, 294–296, 298–300, 303–306, 308,
  312, 315, 318–338, 340, 345–346, 360, 362, 364, 368, 370, 373, 377, 379, 381,
  384, 395, 397–399, 402, 404–405, 408–409, 411, 413–416, 418–419, 421, 423, 426,
  429, 433–435, 437, 439–440, 443, 445–446, 455, 457, 461, 467, 469–470, 472, 474,
  476–478, 480–483, 485–486, 489, 491, 496, 501, 504–507, 509–510, 515–519, 521,
  523, 525–531, 534, 536–540, 542, 544–548, 552–553, 556–557, 562–563, 565, 570,
  575, 577–578, 583, 585, 587–588, 590, 592–596, 598.
  Reason: "media/call transcript prose, not prompt input".
- query→query kept (19): idx 16, 26, 55, 69, 77, 82, 95, 184, 219, 239, 245,
  274, 354, 355, 383, 403, 438, 442, 558.
- Controls unchanged: adversarial 72 command (shell-shape-wins, incl. edge
  cases `true please`, `false alarm`, `help git-push`) + 28 query
  (unmistakable NL, no shell syntax); agent-opencode 100 command
  (pipes/redirects/flags/grep/python -c throughout; `[REDACTED]` tokens do not
  change shape).

## Uncertainty queue (for owner / merge agent)

1. Voice-as-excluded policy: 288/600 voice lines marked excluded on the grounds
   that video/call/movie transcripts are not prompt input. If the project wants
   voice transcripts to count as user input (spoken, not typed), most excluded
   should become mixed instead. This is the load-bearing judgment call.
2. ~8-word mixed/excluded cutoff is a heuristic, not a rule; boundary cases
   (e.g. 178, 189, 264, 482, 556–557, 562) could go either way.
3. Genuine-question keeps inside media sessions (184, 219, 245, 438, 442, 558):
   fine as standalone lines, but session context suggests non-prompt origin.
4. 57 ("For a round one, two, three, four, nine, five, six." counting aloud) →
   excluded; could be mixed.
5. 351 ("I can turn 5 through the lock") → mixed; faint shell reading, kept
   mixed per rule 6 (no known-command first token).
6. Voice text kept verbatim (names like "Sweet James" retained) so gold lines
   join cleanly to sources; PII redaction left to the merge agent.
