# gold-e review — SQuAD/Shakespeare prose, shard 3 (%6==3)

Shard: `data/public_queries.jsonl` in file order, `sha256(source|session|text)%6==3`, first 500 hits.
File lines scanned: 1–3063. All 500 hits fall in `session=shakespeare:tiny`
(Coriolanus Acts 1–5, then Richard III). No SQuAD lines reached in this slice.

## Counts by source/label (new)

| source | label | n |
|---|---|---|
| public-shakespeare | excluded | 500 |

Old labels: all 500 were `query` (mechanical, `annotator=fetch_public`).
New labels: 500 `excluded`, 0 `command`, 0 `query`, 0 `mixed`, 0 `out_of_scope`.

## Old→new changes

- `query → excluded`: 500/500.
  - 350 with speaker-tag markup (`MENENIUS: …`, `First Citizen: …`, `All: …`):
    note `old query wrong: stage dialogue w/ speaker tag; literary prose, not user-typed input`.
  - 150 untagged continuations of the same dialogue:
    note `old query wrong: Shakespeare dialogue continuation; literary prose, not user-typed input`.
- Reason: every line I read (all 500) is Early Modern stage dialogue — declarative
  speeches, choral replies, battle talk. None is shell-shaped, none is a plausible
  modern user-typed agent prompt, all are English (so not out_of_scope). The old
  `query` labels are exactly the declarative-as-query noise described in
  `docs/tinylm.md` §8; keeping them as `query` would teach the router that
  archaic declaratives are agent prompts. `level_hint=L0` (never routes),
  `sigil=null` throughout (verified: no leading `?`/`!`).

## Uncertainty queue (for owner/merge agent)

1. Imperative-shaped stage lines (e.g. `Fill me a bowl of wine.`, `Come, muster men:
   my counsel is my shield;`, `Let me have war, say I;…`) superficially resemble
   agent prompts. I kept them `excluded` (stage context, not user-typed). If the
   merge policy wants imperative literary lines as `query`, say so — I disagree,
   it would pollute query recall with non-user text.
2. 78 lines contain `?` (genuine questions, e.g. `SICINIUS: Was ever man so proud
   as is this Marcius?`). All are archaic/stage-bound; none is a plausible modern
   shell prompt. Kept `excluded`. Same policy question as (1).
3. Terse fragments (e.g. `All: Resolved. resolved.`, `How long is't since?`,
   `SICINIUS: You may, sir.`) could read as `mixed` on terseness alone, but
   `excluded` takes precedence since they are not user-typed input. No action
   unless the merge agent ranks `mixed` above `excluded` for fragments.
4. Shard coverage note: this slice contains zero SQuAD lines (all 500 are
   `shakespeare:tiny`). If SQuAD coverage matters for shard 3, the merge agent
   should check sibling shards — SQuAD questions (modern factual interrogatives)
   are far more query-plausible than these and may deserve different treatment.

Outputs: `data/gold-e-labels.jsonl` (500 recs, schema-validated via
`src/schema.py`), this file. No commits, no other files touched.
