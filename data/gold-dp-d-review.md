# gold-dp-d review: blind second labelling pass, shard d

790 input lines (`data/gold-dp-in-d.jsonl`), labelled from scratch without
seeing the original gold labels. Annotator `gold-dp-d`.

## Counts

| label | n |
|---|---|
| command | 38 |
| query | 40 |
| mixed | 33 |
| out_of_scope | 9 |
| excluded | 670 |

By source:

| source | n | command | query | mixed | oos | excluded |
|---|---|---|---|---|---|---|
| adversarial | 25 | 14 | 9 | 2 | 0 | 0 |
| agent-opencode | 23 | 23 | 0 | 0 | 0 | 0 |
| opencode-assistant | 181 | 0 | 0 | 0 | 3 | 178 |
| opencode-user | 64 | 1 | 30 | 19 | 0 | 14 |
| orch-brief | 18 | 0 | 0 | 0 | 0 | 18 |
| orch-bus | 96 | 0 | 0 | 0 | 6 | 90 |
| public-shakespeare | 249 | 0 | 0 | 0 | 0 | 249 |
| voice | 134 | 0 | 1 | 12 | 0 | 121 |

## Policy decisions (mine; owner adjudicates on merge)

1. Language gate first: any line whose primary language is non-English is
   `out_of_scope`, regardless of source. Covers 3 Devanagari-mixed assistant
   table/vibe lines and 6 orch-bus WhatsApp logs (1 Devanagari, 5 romanized
   Hindi: "Nhi nhi", "Phone ku nahi laga Raha hai", the Saurabh reformatting
   notice, "esa kuch", "poop karne"). A Hindi chat log is both non-English
   and a log; I chose language-first because the English-only router decision
   is the top-level gate.
2. Source-category exclusions per the gold-set note: all assistant narration,
   bus logs/WhatsApp dumps/status prose, brief doc text, and stage dialogue
   are `excluded` (never user-typed at a prompt), even when the wording is
   imperative (e.g. orch-brief "Report: orch-bus emit ...", owner quotes).
   Shell-looking assistant prose (e.g. "orchestrator down # closes managed
   windows only") stays `excluded`: it describes a command, it is not one.
3. Voice transcripts are a background-audio firehose (car videos, security
   lectures, movie dialogue, rap lyrics, meeting audio), not a query log.
   Only one line is an unmistakable agent-directed command ("Yes, send it as
   a PDF to the supply group." -> query). Short generic utterances that could
   plausibly be the occupant ("I'm tired", "Okay, can you hear me?") ->
   `mixed`. Coherent media narration/dialogue/lyrics/garble -> `excluded`.
   Labelling 120 background fragments `mixed` would only pollute the L2+
   fallback pool; they never route at L1 either way.
4. Terse-but-complete imperatives to the agent ("Stop it", "do that", "you
   continue") -> `query`: content depends on context but intent is
   unmistakable. Single-word observations ("overview", "unreliable") ->
   `mixed` per the terse-fragment rule. Bug reports with implied fix ("yo
   the reflex agent sent some shit...", waybar indicator, alt+m + "Note this
   down") -> `query`.
5. "ping self-test ignore" -> `command` (ping-first; shell shape wins,
   LABELING rule 1), though it may be a pasted test token. See queue.
6. When in doubt between query and mixed, chose `mixed` (LABELING rule 6).

## Uncertainty queue (human to decide; my best-guess label is in the jsonl)

- idx 3 (opencode-user, mixed): "also if omarchy is hiring, that might be a
  viable way to contact dhh ... whenever you are able to reach any of these
  people in a personal capacity" — musing vs vague delegation: mixed, or
  should ambient suggestions stay excluded?
- idx 19 (opencode-user, mixed): "it is okay if they are on muse spark." —
  permission statement; mixed or query?
- idx 21 (opencode-user, query): pasted orch-hourly-selfcheck status ending
  "= what is this btw" — query for the trailing question, or excluded as
  pasted prose?
- idx 27 (opencode-user, mixed): "incrementally kept in sync with the source
  code. In active development." — dictated status or pasted doc; mixed or
  excluded?
- idx 120 (opencode-user, mixed): "Meanwhile, you can either listen to the
  music while it up to you." — garbled choice to agent; mixed or query?
- idx 129 (opencode-user, query): "do that" — query or too
  context-dependent (mixed)?
- idx 140 (opencode-user, command): "ping self-test ignore" — real shell
  shape or test token (mixed)?
- idx 745 (adversarial, command): "pwd please" — pwd-first so command, but
  trailing "please" is un-shell-like; command or mixed?
- idx 760 (adversarial, query): "can you show me what ate my disk" —
  unmistakable with the wrapper (query), or terse-core per LABELING ex14
  (mixed)?
- idx 342 (orch-brief, excluded): Owner quote "I need a proof of correctness
  for the ledger. Also prove that it is tamper proof ..." — reads exactly
  like a user request, filed excluded only by the brief-doc source rule.
  Confirm source-rule stands.
- idx 351 (orch-brief, excluded): 'Report: orch-bus emit insta-switch "DONE
  ..."' — imperative brief-task text; excluded or query?
- idx 623 (voice, query): "Yes, send it as a PDF to the supply group." —
  clear command but lone signal inside ASR background noise; keep as query
  training example?
- idx 695/698/699 (voice, mixed): "I'm tired" / "Okay, that's it. Okay." /
  "Okay, can you hear me?" — plausible occupant utterances (mixed) or
  background fragments (excluded)?
- Precedence question: Hindi WhatsApp logs labelled `out_of_scope`
  (language-first) rather than `excluded` (log-first). Confirm.
