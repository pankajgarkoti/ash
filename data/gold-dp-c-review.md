# gold-dp-c review (blind second pass, shard c)

850 lines labeled from scratch per LABELING.md. Independent blind pass: no
access to `data/gold_labels.jsonl` or any prior gold review.

## Counts

| label | n |
|---|---|
| command | 48 |
| query | 44 |
| mixed | 42 |
| out_of_scope | 2 |
| excluded | 714 |

By source:

| source | n | labels |
|---|---|---|
| opencode-user | 72 | query 35, mixed 27, excluded 10 |
| opencode-assistant | 187 | out_of_scope 2, excluded 185 |
| orch-bus | 108 | excluded 108 |
| orch-brief | 22 | excluded 22 |
| public-shakespeare | 256 | excluded 256 |
| voice | 149 | query 1, mixed 15, excluded 133 |
| adversarial | 31 | command 23, query 8 |
| agent-opencode | 25 | command 25 |

## Method notes

- opencode-assistant: all assistant narration / status prose / stage-adjacent
  chatter -> excluded (never user-typed at a prompt).
- orch-bus: all machine logs, digests, watchers, chat previews -> excluded;
  pasted voice-health/orch-doctor machine lines in opencode-user rows were
  also filed excluded on content, not on source tag.
- orch-brief: all brief/task-doc prose -> excluded.
- public-shakespeare: all stage dialogue -> excluded.
- agent-opencode: all shell-shaped (pipes, flags, &&, ;, ~/, known
  commands, multi-line scripts) -> command.
- adversarial: shell-shaped rows (23, incl. `whoami please` / `echo $HOME please`
  per shell-shape-wins) -> command; 8 unmistakable-NL rows -> query.
- opencode-user: full-sentence requests/questions/instructions -> query;
  single-word/terse fragments, bare statements, sign-offs -> mixed per
  rules 4+6 (bias to fast path).
- voice: only one complete agent-plausible question (`Can we get a picture?`)
  -> query; short plausible imperatives/fragments -> mixed; video narration,
  lyrics, background chatter, word salad, test noise -> excluded.
- out_of_scope (non-English): the Chinese OTP line and the `Ho gaya:`
  Hindi-roman line. Code-mixed English-dominant lines (e.g. the Hindi-fragment
  tmux-status assistant line, the `honest` card line with two Hindi words)
  stayed excluded on content.

## Uncertainty queue (for owner; not resolved)

1. [opencode-user] `"say pong"` — quoted 2-word test phrase, kept mixed; query if owner reads it as a direct tell-the-agent order.
2. [opencode-user] `BRANCH:feat/magi-reflex` — kept excluded as branch tag/markup; mixed if owner reads user branch-pastes as prompt fragments.
3. [opencode-user] `Tests are green 19/19 — run orch done hmi-tests ...` — kept query (prose instruction naming a bus command); command if owner wants name-a-command prose to count as shell.
4. [opencode-user] `• trie` — kept excluded as bullet/markup fragment; mixed if owner wants all user-keyed fragments mixed.
5. [opencode-user] `template based daily note functionality inside Neovim. ...` — kept excluded as truncated doc-like prose; mixed if it is a user request fragment.
6. [voice] `How do you say we eat?` — kept mixed; excluded if background chatter, query if read as a language question to the agent.
7. [voice] `I'm waiting, did you do it?` — kept mixed; excluded if dialogue, query if read as a task check to the agent.
8. [voice] `Hello Hello Testing Voice Import, Testing Voice Import` — kept excluded as mic-test noise; mixed if owner wants test phrases as fragments.
9. [voice] `What would someone say if they were sizing you up from a close?` — kept mixed; excluded if narration.
10. [opencode-assistant] `Stale claude killed ... ab numbers ka task sirf OpenCode ke paas hai.` — kept excluded (English-dominant code-mixed log); out_of_scope if owner wants any roman-Hindi line flagged.
11. [orch-bus] `«suchi · 9:32 pm suchi: 🐽»` — kept excluded as emoji-only chat log; out_of_scope if owner wants non-linguistic lines flagged.
