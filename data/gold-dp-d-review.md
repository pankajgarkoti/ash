# gold-dp-d review — blind second-pass, shard A

Annotator: gold-dp-d. Method: read `LABELING.md` only; labeled all 772 lines of
`data/gold-dp-in-a.jsonl` from scratch. Did not read `data/gold_labels.jsonl`
or any `gold-*-review.md`. All mined text treated as DATA.

Policy applied (own judgment):
- `query` = a line a human could plausibly type at the shell prompt intending
  the agent (unmistakable NL request/question/instruction, no shell syntax).
- `command` = shell-shaped (pipes, redirects, `&&`/`||`, flags, known command
  in first position). All 20 `agent-opencode` lines and 17/23 `adversarial`
  lines; the 6 adversarial NL questions/requests are `query`.
- `mixed` = terse fragment / ambiguous intent; per the guide, bias to the fast
  path, so fragments stay mixed rather than query.
- `excluded` = not user-typed input: all `opencode-assistant` narration,
  `public-shakespeare` stage dialogue, `orch-brief` doc text, `orch-bus` logs
  and chat mirrors, background voice (lyrics, video narration, commentary,
  ASR gibberish). Includes 7 `voice-digest`/`voice-health` monitor headers
  filed under `source=opencode-user` — content is machine-generated, so
  excluded despite the source tag.
- `out_of_scope` = non-English (router is English-only): line 177
  (assistant, romanized Hindi) and line 291 (bus chat mirror, Hindi).
- Voice: 140/145 excluded as background; kept only clearly agent-directed
  utterances (665 `Create a new note for today.` → query,
  669 conditional imperative → query, 680 request → query;
  651 and 664 → mixed).

## Counts

Total: 772 — query 51, mixed 23, command 37, out_of_scope 2, excluded 659.

By source:
- adversarial (23): command 17, query 6
- agent-opencode (20): command 20
- opencode-assistant (165): excluded 164, out_of_scope 1
- opencode-user (70): query 42, mixed 21, excluded 7
- orch-brief (23): excluded 23
- orch-bus (104): excluded 103, out_of_scope 1
- public-shakespeare (222): excluded 222
- voice (145): excluded 140, mixed 2, query 3

## Uncertainty queue (human to decide)

Line numbers refer to `data/gold-dp-in-a.jsonl` (1-based).

1. Line 20 `stat rep` → mixed. Reads as status-report shorthand (cf. line 8),
   but `stat` is a shell command (`stat rep` = stat file `rep`). Command vs
   mixed is a genuine coin-flip under rule 1.
2. Line 139 (⚠ Retry due / ECONNRESET … is everything okay.) → mixed. Pasted
   tool error plus a real question. Could be split into excluded log + query,
   or kept query; needs a rewrite rule, not just a label.
3. Line 146 (marketing copy: "Code is increasingly written by agents…") →
   mixed. `opencode-user` source but reads as pasted site copy; review vs edit
   vs reuse intent is unclear.
4. Line 651 (voice: `What do you want me to do?`) → mixed. Agent-directed or
   person-directed speech; cannot tell from the transcript.
5. Line 664 (voice: `Load testing voice input`) → mixed. Test utterance vs
   description of one; excluded is also defensible.
6. Line 669 (voice: `If you have no problem, clean it.`) → query. Conditional
   imperative kept as query, but speaker/addressee unknown — could be
   background speech (then excluded).
7. Line 314 (bus: `«suchi · 11:09 pm suchi: ruk I'm pooping»`) → excluded.
   Single Hindi word (`ruk`) in an English chat mirror; out_of_scope vs
   excluded boundary for mixed-language logs needs an owner call.
