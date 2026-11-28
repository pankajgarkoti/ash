# gold-dp-a review (blind second pass, shard a)

772 lines labeled from scratch per LABELING.md. Independent blind pass: no
access to `data/gold_labels.jsonl` or any prior gold review.

## Counts

| label | n |
|---|---|
| command | 37 |
| query | 50 |
| mixed | 35 |
| out_of_scope | 2 |
| excluded | 648 |

By source:

| source | n | labels |
|---|---|---|
| opencode-user | 70 | query 40, mixed 23, excluded 7 |
| opencode-assistant | 165 | excluded 164, out_of_scope 1 |
| orch-bus | 104 | excluded 103, out_of_scope 1 |
| orch-brief | 23 | excluded 23 |
| public-shakespeare | 222 | excluded 222 |
| voice | 145 | excluded 129, mixed 12, query 4 |
| adversarial | 23 | command 17, query 6 |
| agent-opencode | 20 | command 20 |

## Method notes

- opencode-assistant: all assistant narration / status prose / stage-adjacent
  chatter -> excluded (never user-typed at a prompt).
- orch-bus: all machine logs, digests, watchers, chat previews -> excluded;
  the 7 opencode-user rows that are pasted voice-health/voice-digest
  machine lines were also filed excluded on content, not on source tag.
- orch-brief: all brief/task-doc prose -> excluded.
- public-shakespeare: all stage dialogue -> excluded.
- agent-opencode: all shell-shaped (`|`, flags, `&&`, `;`, `~/`, known
  commands, multi-line scripts) -> command.
- adversarial: cmd-looks-like-query (17) -> command incl. `echo please
  clean up merged branches` (shell shape wins); query-looks-like-cmd
  (6) -> query (all unmistakable NL).
- opencode-user: full-sentence requests/questions/instructions -> query;
  single-word/ternse fragments, bare statements, sign-offs -> mixed per
  rules 4+6 (bias to fast path).
- voice: only complete agent-plausible imperatives/questions
  ("Create a new note for today.", "What do you want me to do?",
  "If you have no problem, clean it.",
  "Okay, so I want to know what the numbers are doing.") -> query;
  truncations / possibly-directed fragments -> mixed; video narration,
  lyrics, background chatter, word salad -> excluded.
- out_of_scope (non-English): the Hindi-dominant assistant line
  ("Kamai mahine ke ...") and the Hindi wa-dm preview
  ("jo blouse ke peeche ..."). Code-mixed "ruk I'm pooping" stayed
  excluded (English-dominant log) — see queue.

## Uncertainty queue (for owner; not resolved)

1. `You did not hvae =to sign off as the orchesstrator lol` (opencode-user,
   kept mixed) — feedback statement vs actionable request.
2. `reap windows not being used including the plan and questions`
   (opencode-user, kept mixed) — `reap` verb unclear; instruction vs
   fragment.
3. `whatsapp testing is off limits now` (opencode-user, kept query) —
   directive vs status note.
4. `Code is increasingly written by agents. ...` (opencode-user, kept
   mixed) — pasted site copy with no instruction; mixed vs excluded.
5. `See you later, bye bye.` (voice, kept mixed) — agent sign-off vs
   background.
6. `What? What is it? What? What is it? Yeah?` (voice, kept mixed) —
   agent-directed vs background.
7. `If you have no problem, clean it.` (voice, kept query) — referent of
   `it` unknown; query vs mixed.
8. `«suchi · 11:09 pm suchi: ruk I'm pooping»` (orch-bus, kept excluded)
   — code-mixed Hindi/English; excluded vs out_of_scope.
