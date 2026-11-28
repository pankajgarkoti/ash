# gold-dp-b review — blind second pass, shard a

Annotator: gold-dp-b. Input: `data/gold-dp-in-a.jsonl` (772 lines).
Method: labeled from scratch using only `LABELING.md` plus the brief's
definitions (query = a line a human could type at the shell prompt intending
the agent; excluded = not user-typed input such as tool output, logs,
generated prose, markup, stage dialogue; out_of_scope = non-English).
The original gold labels and all `gold-*-review.md` files were deliberately
not read. Shell shape wins; explicit `?`/`!` sigils absent here; when in
doubt between query and mixed, chose mixed (fast-path bias).

## Counts

- command: 37
- query: 51
- mixed: 25
- out_of_scope: 0
- excluded: 659
- total: 772

By source:

| source | command | query | mixed | excluded |
|---|---|---|---|---|
| public-shakespeare (222) | 0 | 0 | 0 | 222 |
| opencode-assistant (165) | 0 | 0 | 0 | 165 |
| voice (145) | 0 | 4 | 4 | 137 |
| orch-bus (104) | 0 | 0 | 0 | 104 |
| opencode-user (70) | 0 | 41 | 21 | 8 |
| orch-brief (23) | 0 | 0 | 0 | 23 |
| adversarial (23) | 17 | 6 | 0 | 0 |
| agent-opencode (20) | 20 | 0 | 0 | 20 |

Notes on the bulk calls: all `public-shakespeare` lines are stage dialogue;
all `opencode-assistant` lines are generated narration/progress prose
(including one transliterated-Hindi line, filed excluded as prose rather
than out_of_scope); all `orch-bus` lines are logs, status emits, or quoted
chat logs; all `orch-brief` lines are brief doc text — even the ones that
read as instructions (e.g. quoted owner speech) are not shell-prompt lines.
All `agent-opencode` lines are shell-shaped tool invocations a human could
type, hence command. Of 8 excluded `opencode-user` lines, 7 are automated
voice-digest/voice-health log lines injected under the user channel and 1
is pasted marketing copy with no directive. No non-English user-plausible
lines were found, hence out_of_scope is 0. The 4 voice queries are
`What do you want me to do?`, `Create a new note for today.`,
`If you have no problem, clean it.`, and
`Okay, so I want to know what the numbers are doing.` The `echo please
clean up merged branches` adversarial trap is filed command: shell shape
wins per rule 1.

## Uncertainty queue (human decide; labels above are provisional per rules)

1. `stat rep` (opencode-user, filed mixed) — abbreviation for "status
   report" vs literal `stat` command with arg. Lean query, kept mixed.
2. `reap windows not being used including the plan and questions`
   (opencode-user, mixed) — "reap" is nonstandard; presumably kill idle
   tmux windows. Needs a canonical reading.
3. `Roll them tools` (opencode-user, mixed) — roll dice, load tooling, or
   typo? Unrecoverable without context.
4. `good night.` (opencode-user, mixed) — session sign-off chatter or an
   end-of-session intent the router should treat as no-op? Policy call.
5. Error-log paste ending `is everything okay.` (opencode-user, query) —
   should pasted-log-plus-question lines count as query, or be split /
   excluded as log contamination?
6. `Task (owner request):` / `website-revamp: ... clean + academic`
   (opencode-user, mixed) — are verbless task titles queries or mixed?
7. Marketing-copy paragraph via the user channel (opencode-user,
   excluded) — pasted context with no directive. Confirm excluded rather
   than mixed.
8. `I'm basically going to go find my prank when something is playing on
   the speakers.` (opencode-user, mixed) — looks mistranscribed; what is
   the transcription-error policy (mixed vs excluded)?
9. `Load testing voice input` (voice, mixed) — user announcing a voice
   test to the agent, or mere test narration? Excluded would also defend.
10. `Let's see what we can see.` (voice, mixed) — exploration narration to
    the agent vs stray speech.
11. `Visual Recognition.` (voice, mixed) — verbless noun phrase as feature
    request vs media title.
12. `What volunteers should have.` (voice, mixed) — fragment question vs
    stray speech.
