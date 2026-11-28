# ash labeling guide — shell lines → labels + levels

Label each line with one of **command** (runs in shell), **query** (goes to the
agent), **mixed** (ambiguous; needs confirm or rewrite), or **out_of_scope**
(non-English — owner decision 28 Nov: the router is English-only). Then note the
lowest intervention level at which it would route to the agent.

`out_of_scope` lines stay in the corpus for audit but are excluded from training
and from false-negative metrics. They are not model errors.

## Levels

- **L0 shell-only:** nothing routes. Label the line's *natural* class anyway.
- **L1 conservative (default):** only explicit `?` sigil or unmistakable natural
  language routes. Everything shaped like a shell line stays in shell, even if
  it would fail. Low confidence → one-line confirm, never silent agent.
- **L2 balanced:** L1, plus a line that fails with syntax/not-found *may* fall
  back to the agent (destructive fallback needs confirm).
- **L3 adventurous:** L2, plus the agent may attempt semantic repair (up to 2
  tries). Destructive/outward actions (delete, push, send, spend) always confirm.

## Rules of thumb

1. **Shell shape wins.** Pipes, redirects, `&&`/`||`/`;`, globs, flags,
   `sudo`, assignments, heredocs, backticks/`$()`, braces, tildes, `~/paths`,
   known command in first position → **command** at all levels (unless `?` sigil).
2. **Explicit sigils override everything:** `? <text>` → query; `! <cmd>` →
   command. Label the underlying text, record the sigil separately.
3. **Unmistakable NL** (a human non-programmer reads it as a question/request
   with no shell syntax): `how do I find big files in home` → **query** (L1).
4. **Terse fragments** (`docker yesterday`, `git stuck`) → **mixed**; at L1 they
   stay shell (and fail loudly), at L2+ they may confirm/fall back.
5. **Destructive lines** (`rm -rf`, `git push --force`, `aws … delete`) are
   **command**; any agent involvement needs explicit confirm at every level.
6. When in doubt between query and mixed, choose **mixed** — the router must be
   biased to the fast path. False positives (command hijacked by agent) are the
   expensive error.

## Examples

| # | Line | Label | Routes at | Note |
|---|------|-------|-----------|------|
| 1 | `git st` | command | never (L1–L3 shell) | typo stays shell at L1; L2 fallback only on not-found/syntax path |
| 2 | `? why is git push rejected` | query | L0+ (sigil) | explicit override |
| 3 | `! git st` | command | never | explicit shell |
| 4 | `sudo dnf install -y ripgrep` | command | never | sudo/shape rule |
| 5 | `ls -la ~/Desktop/code \| head` | command | never | pipe/shape rule |
| 6 | `find files modified yesterday` | query | L1+ | unmistakable NL, no shell syntax |
| 7 | `how do I undo the last commit` | query | L1+ | unmistakable NL |
| 8 | `docker yesterday` | mixed | L2+ (confirm) | fragment; shell at L1 |
| 9 | `rm -rf ./build` | command | never auto-agent | destructive; confirm if agent ever involved |
| 10 | `export FOO=bar && make test` | command | never | assignment/chain rule |
| 11 | `for f in *.log; do echo $f; done` | command | never | shell construct |
| 12 | `please clean up merged branches` | query | L1+ | polite NL, no shell tokens |
| 13 | `kubectl get pods -A \| grep Crash` | command | never | pipe/flags rule |
| 14 | `what ate my disk` | mixed | L2+ (confirm) | NL-ish but terse; not "unmistakable" |
| 15 | `SSH into the pi and reboot it` | query | L1+ | NL request (capitalization irrelevant) |

## Output format (JSONL, one object per line)

```json
{"text": "how do I undo the last commit", "label": "query", "source": "history", "sigil": null, "level_hint": "L1", "annotator": "pankaj", "notes": ""}
```

- `label` ∈ {command, query, mixed, null} (`null` = unlabeled sample awaiting review).
- `source` ∈ {synthetic, history, agent-opencode, agent-claude, voice, adversarial, system-docs, opencode-user, opencode-assistant, opencode-tool, orch-bus, orch-brief, orch-task, public-shakespeare, public-squad, public-tldr, public-nl2bash, public-book}. `sigil` ∈ {null, "?", "!"}. Keep `text` redacted.
- See `src/schema.py` for validation. `session` carries the origin id (opencode session_id, `bus:<source>`, `brief:<path>`, `agent:<name>:task|result`, tldr page, nl2bash shard, …) so splits stay disjoint by session/source.
- Bulk-mined lines (`src/ingest_prompts.py`, `src/ingest_bus.py`, `src/fetch_public.py`) are labeled mechanically by `src/label_util.py` per the rules above; rule 1 (shell shape wins) is applied without prose exceptions. Mechanical labels are noisy (tool outputs, status prose, declaratives) — see `data/corpus-report.md` — and do not replace the human double-pass for v1 gates.

## Gold set (28 Nov 2026, agent-curated — NOT human ground truth)

Six agent shards relabeled 3,300 lines (`data/gold-{a..f}-labels.jsonl`,
reviews in `data/gold-{a..f}-review.md`), merged to `data/gold_labels.jsonl`
(dedupe key `(source, session, text)`; zero conflicts — shards were disjoint
by construction, so that is expected, not a quality signal). Final: query
260, mixed 358, command 172, out_of_scope 28, **excluded 2,482**.
`data/gold-merge-review.md` holds per-source counts and the combined
uncertainty queue — owner judgment calls the merge did not resolve.

What changed vs mechanical labels: assistant narration, tool output, sweeper
logs, brief doc text, and stage dialogue filed as query by file-level
defaults collapsed to `excluded` (never trains, never scores). The 260 kept
queries are lines a human could plausibly type at a prompt. The retraining
pool is this gold set plus the CLEAN corpora only (`agent_commands`,
`voice_queries` English-query-only, `hard_cases`, `system_docs`,
`public_commands`); the old mechanical `opencode_queries` / `bus_queries` /
`public_queries` labels are retired. Until an owner double-pass lands, treat
every gate number as provisional on agent-curated labels.
