# gold-d review — SQuAD/Shakespeare prose, shard 2

Annotator: gold-d. Source file: `data/public_queries.jsonl`.
Selection: file order, `sha256(source|session|text) % 6 == 2`, first 500 hits.
File lines scanned to fill shard: 3159 (shard sits entirely in the
Shakespeare prefix, sessions: `shakespeare:tiny` only).

## Counts by source / label (new)

| source | label | n |
|---|---|---|
| public-shakespeare | excluded | 500 |

Old mechanical label for all 500 lines: `query` (fetch_public file-level default).
No `command`, `mixed`, `query`, or `out_of_scope` survivors: every line is a
sentence/fragment of Shakespeare play text (Coriolanus through Richard III),
i.e. generated prose and/or speaker-tag markup — never user-typed prompt input.
Zero non-English lines (Early Modern English is English), zero shell-shaped lines.

## Old → new change list

query → excluded: 500 / 500.

Reason breakdown (per-line `notes` in `data/gold-d-labels.jsonl`):

| reason | n |
|---|---|
| speaker-tagged play dialogue (markup/generated prose), not prompt input | 327 |
| archaic theatrical diction, not plausible modern prompt input | 63 |
| declarative play prose, not a request/question a user would type | 47 |
| theatrical proper-noun/context (play prose), not prompt input | 33 |
| question-shaped play prose/theatrical address, not plausible prompt input | 15 |
| exclamatory/fragment play prose, not a request | 14 |
| rhetorical aside with archaic contraction, manually reviewed | 1 |

Sigils: all null (no `?`/`!` overrides present). `level_hint`: `never`
(excluded lines never route). `session` preserved (`shakespeare:tiny`) so
splits stay disjoint by source/session.

Judgment rule applied: `excluded` = NOT user-typed input (tool output, log,
generated prose, markup, sweeper text). A line keeps `query` only if a human
could plausibly type it at the prompt intending the agent. Play dialogue —
even when question- or imperative-shaped ("Have you an army ready, say you?",
"Let him be apprehended.") — fails that test: archaic diction, theatrical
addressees, and stage context make modern prompt use implausible. One flagged
generic-question shape ("Who is't can blame him?") was manually reviewed and
kept excluded (archaic contraction, rhetorical aside).

## Uncertainty queue (owner)

Highest-risk calls if the merge agent wants spot checks (recommendation:
keep all excluded):

1. `Have you an army ready, say you?` — clean yes/no shape; excluded on
   theatrical noun + play context. Could read as `mixed` text-alone.
2. `Did you confer with him?` — generic question; pronouns bind to play
   characters. Alternative: `mixed`. Keep excluded.
3. `How now! what news with you?` — news-question shape; archaic framing
   ("How now!"). Keep excluded.
4. `Where is he? call him hither.` — generic question + archaic imperative
   in one line. Keep excluded.
5. `Let him be apprehended.` — bare imperative, agent-instruction-shaped out
   of context; is a play seizure order. Keep excluded.
6. `Tell Valeria, We are fit to bid her welcome.` — message-relay imperative;
   proper-noun addressee. Keep excluded.
7. `Please you To hear Cominius speak?` — polite-request shape ("Please…");
   archaic + proper noun. Keep excluded.
8. `Ten the clock there.` — terse time fragment; closest thing to a `mixed`
   candidate in the shard; is a play fragment. Keep excluded.
9. `Who is't can blame him?` — manually reviewed (see above). Keep excluded.

No `out_of_scope` judgment was needed anywhere in this shard. The shard's
headline for the merge agent: SQuAD-style file-level `query` defaults do not
transfer to Shakespeare prose — all 500 flip to `excluded`.
