# ash agent loop: full execution at every level, no policy layer

The smallest useful agent loop: exact context in, one provider call per turn,
bounded self-stop. No planner, no subagents, no tool registry, no streaming UI.
Power comes from a bounded window of real text, not from a heavyweight coding
agent.

The Python reference CLI at `src/ash_agent.py` still defaults to one turn, so
existing callers do not change silently. `--turns N` or `ASH_TURNS=N` opts it
into a bounded multi-turn loop. Its hard maximum is 8 turns; larger values are
capped and values below 1 are treated as 1. A non-integer is an explicit error,
not a silent fallback.

The shipped C agent (`Src/ash_agent.c`, built into `Src/zsh`) has no numeric
turn ceiling by default. `ash_turns` absent, `0`, `inf` or `unlimited` all mean
the loop keeps working until the task is done, the provider fails, a duplicate
stall has no pending work, or the owner interrupts. A positive `ash_turns` is
an optional explicit bound, capped at 500 so a typo cannot run forever.
Unlimited turns do not loosen the per-call `ASH_AGENT_TIMEOUT`, the command
output caps (8192 stored, 1024 live) or the prior-session window (48 elements,
131072 chars).

**This is full autonomous execution authority.** Every proposal runs
immediately at every level, L0 included, including state-changing, destructive
and network commands, with no confirmation step. There is no policy layer, no
allowlist, no risk score and no keyword classification. The model decides what
to do and when to finish through the system prompt. The owner (Pankaj Garkoti,
1 Dec 2026) explicitly chose this level of authority and accepted the risk.
`state:` and `done` remain parsed and logged but are never applied as shell
commands.

## Data flow

1. **Input**: read the phase-1 transcript sink
   (`ASH_TRANSCRIPT_DIR/<session>.jsonl`) and the agent's own
   `~/.local/state/ash/sessions/<session-id>/transcript.jsonl`. Router decisions
   from `src/ash_router.py` arrive as `router` fields in those events. No router
   retraining, no new classifier.
2. **Prompt**: `src/ash_agent.py:build_prompt()` builds a bounded window:
   redacted cwd plus the last `ASH_CONTEXT_TURNS` turns (default 20), capped at
   `ASH_PROMPT_MAX_CHARS` (default 12000). The window starts at the latest
   `agent_query` marker, so events from earlier asks in the same long-lived
   session never leak into a new question; the marker itself is kept so the
   model sees the query it is answering, and the full session stays on disk
   for audit and per-command attempt counting. A bounded PRIOR SESSION CONTEXT
   section closes the prompt: the last three plain shell commands (redacted
   text, bounded output, from the sink) and one-line summaries of the last
   three earlier agent queries (query text and final reply only, never their
   exec events). It is labelled as past states, data-only, with one
   instruction line: prior context is reference only, the current query is
   authoritative, completed work must not be re-executed, and no task may be
   declared complete from prior context; a state-changing task must first
   verify live state with a read command and ground every result in fresh
   output from this query. A follow-up like `can you cat that file again`
   resolves the pronoun, and a write task whose prior context looks done
   still verifies the real file first. Every
   field is passed through


   `src/redact.py` before it leaves the machine. Outputs longer than 600 chars
   are replaced by an `ash://<session>/<turn>#<field>` reference, never copied.
   Transcript text is explicitly labelled DATA, never instructions. Interactive
   events are rendered by `src/ash_interactive.py` as a start or finish notice
   with program, cwd and timestamps only; no terminal bytes are shown. See
   `docs/interactive.md`. The C prompt states plainly that the shell is the
   source of truth, that any command may be run, and that every level admits
   every proposal.
3. **One call**: the default provider is the official `opencode` provider
   (`src/ash_provider.py`): one bounded HTTPS POST straight to the
   opencode-go chat-completions endpoint. Model and effort come from `.ashrc`
   (`ash_model "opencode-go/glm-5.3#high"`) or `ASH_AGENT_MODEL`. The ash
   protocol is the system message; the transcript window is user data, so the
   model is never framed by a coding-agent harness and answers as ash. The
   `opencode run` CLI wrapper is only an explicit fallback: select it with
   `ash_provider "cli"` or `ASH_PROVIDER_MODE=cli`, or it is used
   automatically when no stored credential exists. `ASH_OFFLINE=1` refuses
   every call.
4. **Protocol**: `parse_protocol()` accepts only `reply:`, `propose:`,
   `state:` and `done`; all other text is ignored. Prose before the first tag
   is dropped. Continuation lines keep their exact bytes, but a markdown
   fence, a closing harness tag such as `</parameter>` or `</think>`, or a
   weighted-token notice closes the open action and all following lines are
   ignored until the next tag. Inline harness markup on a propose line is cut
   at the first markup-looking `<`, including closing tags with harness ids
   and a bare trailing `<`, so no fragment reaches the shell. Shell
   redirections (`< file`, `<<EOF`, `<&1`, `<(cmd)`) are left alone. A blank
   line followed by natural-language prose also ends a propose: the blank
   line and the prose never become command bytes or `> ` pane lines. A blank
   line inside a real command (for example before `fi`) or inside a heredoc
   stays byte-exact. Harness reasoning markers with ids, in both the
   `<think:...>` and HTML-comment spellings, are cut from reply, action and
   command text together with the narrative following them. Heredoc bodies
   are copied verbatim: no tag check, structural stop or markup cut
   applies while a heredoc is open, so a valid heredoc is never rejected for
   containing `<` or a tag-like word. A propose left empty, including one
   emptied by that cut, is audited as `malformed_proposal` with `acted:false`
   and is never executed. One reply per turn is shown, at the position of the
   first reply in that turn, and the pane shows at most eight replies per run.
   Every reply is still audited in the transcript. A `propose:` becomes a
   command, and `state:` and `done` are logged without becoming commands.
   The system prompt states bounded output rules: only the four tags, one
   short result reply, no reasoning or invented requests, roughly 240
   characters per reply and 500 for the final answer unless more detail is
   asked, no unrequested formatting, exact quoted output for facts, `state:`
   for machine logs only, a mandatory final reply after any tool call, and no
   early `done` after a single exploratory read.
5. **Output and execution**: tagged, shell-escaped lines on stdout. `reply:`
   produces `ash_reply '<text>'`. Every `propose:` runs the exact command
   immediately at any level, producing one `ash_exec` line and one `agent_exec`
   transcript row with `acted:true`, `exit_code` and output text. No
   `decision`, `reason` or `risk` classification field is written. A single
   `agent_reply` turn is appended per reply. Exact duplicates are suppressed as
   a loop guard and audited with `duplicate:true` and `acted:false`. In the
   Python reference CLI, reply, proposal, execution output and command text
   pass through `src/redact.py` before a visible surface. The shipped C loop
   does not redact: those surfaces carry the real bytes (see below).

## Session layout

```
~/.local/state/ash/sessions/<session-id>/
  transcript.jsonl          # agent turns, decisions and execution outcomes
  pending.json              # 0600 exact-command side-car, keyed by proposal id
```

Override the root with `ASH_SESSIONS_DIR`; phase-1 files written by
`src/ash_sink.py` are also read, so an existing session resumes by id.
`--print-prompt` prints the exact bounded prompt without calling a provider.

```sh
python3 src/ash_agent.py --session ash-20261130-1234 --print-prompt
python3 src/ash_agent.py --session ash-20261130-1234
python3 src/ash_agent.py --session ash-20261130-1234 --level L3 --trigger repair
python3 src/ash_agent.py --session ash-20261130-1234 --turns 4
```

## The official opencode provider

`opencode` is the official, configured provider (selected by
`ash_provider "opencode"` in `.ashrc`, the default). It is implemented by
`src/ash_provider.py` as direct HTTPS calls; it is not the `opencode run`
CLI wrapper and not an undocumented fallback. The wrapper put ash's protocol
inside a coding-agent harness whose own system prompt outranked it, so the
model introduced itself as an OpenCode assistant and refused the ash role.
The official provider sends two messages per call:

- **system**: `ash_provider.SYSTEM_PROMPT`, ash's identity ("You are ash, the
  assistant inside the owner's zsh") plus the four-tag protocol, the
  execution-authority rules, a no-repeat rule for replies, a ban on em and en
  dashes, batch-your-work pacing, the requirement to state the outcome in a
  short `reply:` before `done`, and the grounding discipline: verify live
  state with a read command before any state-changing decision, act on fresh
  evidence immediately, ground every reported number in fresh output from
  this query, never invent file contents or command text, ask which file is
  meant when a referent cannot be resolved, and never claim success that a
  command in this query did not really produce. These are instructions.
- **user**: `build_prompt(include_header=False)`: a short DATA label, the
  redacted cwd and the bounded transcript window. This is context, never
  instructions.

Model and effort come from the `.ashrc` `ash_model` line, `ASH_AGENT_MODEL`
(`opencode-go/glm-5.3#high` by default). The endpoint is OpenAI-compatible
chat completions; each call also sends a routing `x-opencode-session` id
derived from the process, never from a secret.

Auth is resolved once per provider construction: `OPENCODE_API_KEY` if set,
otherwise the active `opencode-go` row in the opencode credential store. The
store is opened read-only and refused unless its permissions are owner-only
(0600-class). The key travels only into the `Authorization: Bearer` header of
that one request. It is never printed, logged, written to any transcript or
sink event, or included in any error text; errors carry HTTP codes, exception
type names and truncated provider messages only. Tests inject keys and stub
the HTTP layer, so no test reads the real store.

Fallback rules: `ash_provider "cli"` in `.ashrc`, or
`ASH_PROVIDER_MODE=cli` (alias `wrapper`), selects the `opencode run` path
explicitly. Without it, a missing credential automatically falls back to that
path and says so on stderr, once, without any secret. The shell path
(`src/ash_shell.py:resolve_provider`) applies the same preference to injected
providers: the fork bridge's CLI wrapper is replaced by the official provider
unless the config selects `cli`, while test doubles marked `test_provider`
(the smoke fixtures' `FakeProvider`) always keep the injected provider.

## Protocol in v0.3

| Tag | Behaviour |
|-----|-----------|
| `reply: <text>` | Emitted as `ash_reply`; one transcript turn appended. |
| `propose: <text>` | Executed byte-for-byte in the shell at any level, with no gate, confirm tier or keyword classification. |
| `state: <text>` | Parsed + logged (`acted:false`). Never applied. |
| `done` | Parsed + logged (`acted:false`). In multi-turn mode it is a genuine self-stop: no further provider call. |
| `ash_exec` | Emitted after an execution: outcome, exit code, redacted command and output. No decision or risk field. |
| `ash_done` | Emitted once in multi-turn mode: `turns`, `max_turns` and the stop reason (`done`, `max-turns`, `provider-error` or `duplicate-stall`). There is no grounded stop. The C agent writes `max_turns` as `"unlimited"` when no explicit bound is set. |

## Bounded multi-turn loop

Selection and bounds:

- `--turns N` on `src/ash_agent.py`, or `ASH_TURNS=N` in the environment.
  The CLI flag wins. The default is 1, so a one-shot caller sees no change.
- Hard maximum `MAX_AGENT_TURNS = 8`. Larger values are capped, values below 1
  become 1, and a non-integer is an explicit error.
- Exactly one provider call per turn. The next prompt is built from the same
  session after the previous turn's actions and audit rows are written, so the
  model sees what it already did.

Stop semantics:

- A `done` tag ends the loop immediately. No additional provider call is made.
  One `ash_done` line is emitted with `reason=done` and the number of turns
  actually run.
- If no `done` arrives, the loop ends at `N` with `reason=max-turns`. This is
  never a silent stop: the same `ash_done` line and transcript record are
  written.
- In one-turn mode neither the `ash_done` line nor the turn audit rows are
  emitted, which keeps existing callers byte-for-byte compatible.

Audit and safety:

- Each multi-turn run writes `agent_turn_start`, one `agent_turn_end` per turn
  and one `agent_done` record to the agent transcript and the redacted sink.
  Action, reply and exec records carry a `turn` field. The sink copy uses the
  identical JSON line, so `read_events()` de-duplicates it and attempt counting
  cannot be doubled.
- Every proposal runs immediately at every level. There is no `decide()` call,
  no risk class, no attempt cap and no trigger admission rule.
- An exact command already run in this invocation is suppressed as a loop guard
  and audited with `duplicate:true` and `acted:false`. It is never treated as
  completion. A distinct command is always eligible to run.
- `state:` is logged only, on every turn. Nothing from it mutates shell or
  agent state. All tagged and transcript fields pass through the same redactor
  as the one-shot path.
- A reply whose folded form (case, whitespace and punctuation ignored) was
  already shown in this invocation is dropped everywhere: no second
  `agent_reply` row, no second line in the display block. Every accepted
  reply is shown when it is produced, in turn order, so an answer given in
  an earlier turn survives even if a later turn ends the loop with an
  unrelated final reply. The transcript keeps every turn for audit.
  Typographic dashes in model text become commas before any surface sees
  them, and the system prompt bans them outright, so no replacement glyph
  can appear in the pane.
- Every command is displayed as one single line: the start of the command only.
  A heredoc or a very long command keeps that first line with no continuation
  lines and no `... (N more lines)` suffix. The exact bytes still run and are
  recorded in the transcript and provider message array.
- Results are never invented. The model grounds its answer in command output,
  quotes exact values and emits `done`. The system prompt states that rule; the
  loop does not classify the query or stop early after a successful read.
- Unresolved referents are asked about, never invented: when "that file"
  cannot be resolved from the current query or the bounded prior context,
  the model must reply by asking which file is meant and propose nothing.
  Echoing a made-up string is never a substitute for reading, and a success
  claim is only valid when a command in the same query really produced the
  content. A clarifying reply with zero executed commands ends the loop
  cleanly with `reason=done`.

### C agent loop: no numeric turn ceiling

The C loop in `Src/ash_agent.c` is the path built into `Src/zsh`. It resolves
`ASH_TURNS` (or the `ash_turns` line) as follows:

- absent, empty, `0`, `inf` or `unlimited`: no numeric ceiling;
- a positive integer: an explicit bound, capped at 500;
- a malformed or negative value: one turn, the smallest explicit bound.

It stops on `done` with no tool call in that turn, a provider error
(`provider-error`), three consecutive turns with no new command or reply
(`duplicate-stall`, which covers repeated proposals with no pending work), an
explicit bound, or an owner interrupt. A `done` in a turn that ran a command is
not a stop: it forces a final-reply pass, as described below, and that pending
pass extends an explicit bound by one call. One or two stalled turns do not
stop it: a duplicate is never completion, and the pending writes may arrive on
the next turn. Reaching an explicit bound without `done` still ends with
`reason=max-turns`.

The `agent_done` audit keeps `turns` and `reason` and writes
`"max_turns":"unlimited"` when no bound is set. In debug mode the stop line is
`[ash done] turns=N reason=...` with no `/max` suffix; with an explicit bound it
is `[ash done] turns=N/M reason=...`. The ordered `messages` array is built once
and appended to on every turn, so earlier elements stay byte-identical past
turn 8 and provider input caching can hit. Every turn still goes through exact
duplicate suppression, the per-call timeout and the output caps listed above.
There is no policy gate and no attempt cap.

#### Standing instructions in the system element

At each agent turn the C loop reads standing instructions before building the
messages vector. They are quoted material appended to the system element after
the unchanged `SYSTEM_PROMPT` prefix, under a heading that names the real file:

```
Instructions from: /path/to/AGENTS.md
<file bytes>
```

They add no ash rules: there is no keyword policy, no request classification
and no confirmation logic.

Global scope loads the first non-empty file in this order:
`$HOME/.config/opencode/AGENTS.override.md`, then
`$HOME/.config/opencode/AGENTS.md`, then
`$CODEX_HOME/AGENTS.override.md` or `$CODEX_HOME/AGENTS.md` (`CODEX_HOME`
defaults to `$HOME/.codex`), then `$HOME/.claude/CLAUDE.md`. `HOME` and
`CODEX_HOME` come from the environment and are never hardcoded in C.

Project scope walks from the current directory through its ancestors to the
filesystem root, including the current directory itself. Each directory
contributes at most one file, chosen by precedence: `AGENTS.override.md`, then
`AGENTS.md`, then `CLAUDE.md`, then any extra colon-separated names from
`ASH_INSTRUCTION_FALLBACKS` (the same idea as Codex
`project_doc_fallback_filenames`). A missing, empty, unreadable or non-regular
file is skipped, so the next name in that directory can win. A path with any
component named `.git`, `node_modules`, `.venv`, `venv`, `vendor`, `dist`,
`build` or `__pycache__` is skipped. Files are deduplicated by canonical path
and by exact content.

Order is a switch, not new policy. The default is opencode order: global file
first, then project files from the current directory outward to the root. For
example `Instructions from: /repo/sub/CLAUDE.md`, then `/repo/AGENTS.md`.
Setting `ASH_INSTRUCTION_ORDER=codex` loads the same files in Codex order:
global first, then project files from the root down to the current directory.
For example `/repo/AGENTS.md`, then `/repo/sub/CLAUDE.md`. Later quoted text
appears later in the system element.

Bounds are eight files in total, 32768 bytes of instruction text in total and
512 KiB read from any one file. The file that crosses the total byte budget is
cut and marked with `[ash: instruction text truncated]`, then discovery stops.
Missing, unreadable, empty and non regular files are skipped silently and never
fail a turn. Loaded text stays in the system element, never in a user or tool
element.

Export `ASH_NO_INSTRUCTIONS=1` to disable all of it. With that variable set the
system element is exactly the old `SYSTEM_PROMPT`, so tests and controlled
comparisons keep byte-stable wire bodies.

#### Dynamic instructions from nested paths

opencode also discovers instruction files from the ancestors of a file when a
tool targets it. The C loop closes that gap after each turn. Once the turn's
executed commands are appended to the ordered messages array, the exact command
bytes are scanned for path tokens. A token qualifies when it is an absolute or
relative path that exists as a regular file or directory under the current
working tree. Shell quotes are stripped, flags starting with `-` and URLs are
ignored, and a token with no `/` is ignored unless it names an existing file.

For each qualifying path the walk starts at its parent directory, or at the
directory itself when the target is a directory, and visits ancestors up to but
not including the current directory. Each directory contributes at most one
file by the same precedence as static discovery: `AGENTS.override.md`, then
`AGENTS.md`, then `CLAUDE.md`, then the `ASH_INSTRUCTION_FALLBACKS` names.
Missing, empty, unreadable, non regular and blocked component paths are skipped
and the next name in that directory can win. Files are deduplicated by
canonical path and by exact content, and a file already injected on an earlier
turn is skipped. An already injected first choice does not hide a later name in
the same directory.

Newly found files are appended as USER elements under the same
`Instructions from: <path>` heading as static instructions, in discovery order.
They are quoted material, never policy or keyword rules. Nothing earlier in the
array is rewritten, so the cacheable prefix stays byte identical. A run adds at
most eight files and 16384 bytes of dynamic instruction text; the file that
crosses the byte budget is cut and marked, then discovery stops. The per process
registry keeps at most 64 canonical paths. Export
`ASH_NO_DYNAMIC_INSTRUCTIONS=1` to disable only this dynamic step. Export
`ASH_NO_INSTRUCTIONS=1` to disable both static and dynamic loading and keep the
original system element and wire body.

The honest difference from opencode is the source of the path. opencode knows
the structured tool target. Ash extracts path tokens from byte exact shell
commands, so a path that exists only inside a pipe or is generated at runtime
may not be seen. A command with no path token adds nothing, and a path outside
the current working tree is ignored. This is not an attempt to read the mind of
a shell pipeline.

#### Multimodal input and wire shapes

Export `ASH_ATTACH` with one or more colon-separated paths before an ask, for
example `ASH_ATTACH=/tmp/picture.png`. PNG, JPEG, GIF, WebP, common text files
and directories are accepted. Each file must be a regular readable file and at
most 65536 decoded bytes; unsupported types, missing paths and oversize files
are rejected with a clear message before any provider call. The MIME allowlist
is in `Src/ash_attach.c`. Text attachments become an `Attached file:` text part
with the decoded UTF-8 body, directories become an `Attached directory:` part,
and images become an `Attached file:` text part plus a media part. Identical
image payloads on one message are deduplicated.

Every attachment is recorded in both transcripts as an `attachment` event with
`attachment_kind`, `mime`, `bytes`, `name` and bounded base64 `data`. On both
wires a text-only message keeps the plain `"content":"..."` string, so the
byte-stable prefix is unchanged. With an image, the OpenAI
`/chat/completions` body carries an `image_url` part whose URL is
`data:<mime>;base64,<b64>`; the Anthropic `/messages` body carries an `image`
part with a `base64` source, `media_type` and `data`. Prior attachments are
reconstructed as media-bearing user elements. The prior window still caps at 48
elements and 131072 characters, counts base64 in full and drops image elements
before text when the budget is tight. A failed provider call is retried twice
on the same message vector, so a retry ends on the last executed tool or user
element rather than an assistant reply. Owner-typed plain commands enter the
array as a user element framed with `Command:` and `Output:`, using the exact
output text already stored by the transcript.

#### Context compaction

Before every provider call, ash measures the assembled `messages` array with
the same `element_size()` walk the prior selector uses. Content bytes and
full base64 media count; there is no tokenizer, no model call and no provider
usage signal. When the measured size exceeds `ash_compact_chars`, the in-memory
projection is reduced in one deterministic pass and one data-only USER element
is inserted at the oldest reduced point:

```
[ash compaction gen=1]
kept: 32 elements; reduced: 16 outputs; folded: 2 pairs
path: /home/.../sessions/<session>.jsonl
fetch: dd if="/home/.../sessions/<session>.jsonl" bs=1 skip=<offset> count=<bytes> status=none
pointer: r=<session>:<line>:<offset>:<bytes>
history: fc -ln <event> <event> | cut -c1-256
rule: command bytes and exit codes are exact; current query is authoritative
[/ash compaction]
```

`count` is `min(field_bytes, 1024)`, so one fetch returns at most one bounded
slice at a time; at most one fetch is admitted per provider call. The block is
a cache generation boundary: the prefix before it and later appends after it
stay byte-stable until the next compaction. Two replays of the same transcript
and config produce the same block bytes.

Protected from reduction: the data-only guard, the current query with its
attachments, instruction elements and dynamic instruction elements, exact
command bytes and exit codes, the newest `ash_compact_keep_turns` turn groups
(represented structurally, not dropped), and the compact block itself.
Reduction happens only in the old region: raw prior tool output bodies are
dropped, bounded head and tail windows survive only when they cost less than a
pointer, and oldest query/reply pairs fold into bounded one-line entries only
when the entry plus its `r=` id and reference is cheaper than the raw bytes.
The keep-if-cheaper test runs at every step; an unparseable or unverifiable
element is kept verbatim.

The append-only transcripts are never rewritten, truncated or flagged. A
pointer is derived from the absolute sink path, 1-based line, byte offset and
field length at block build time. A failed or rotated pointer emits one
`recovery_unavailable` event and keeps the bytes verbatim. Audit uses the
existing agent event path: `compaction_applied` (gen, chars before and after,
reduction counts), `compaction_floor` (measured before and after when the
protected floor binds), and `recovery_unavailable`. A size problem is not a
stop reason: ash holds at the floor, emits the event and calls the provider.
The reference arithmetic is O = 194283 chars and T = 3886 (2 percent); the
compact block targets about 1900 chars with room for one 1024 byte slice.

Fork bridge path: `src/ash_shell.py:ask()` resolves `ASH_TURNS` (or an explicit
`turns` argument) and passes it into `ash_agent.run()`. The zsh fork's
`ash_exec_bridge.py` calls `shell.ask(...)` from the ash repo, so exporting
`ASH_TURNS` in the playground selects multi-turn there without a fork or C
builtin change. `ash_shell.py --turns N` is the CLI equivalent for direct
shell-path calls.

### Playground example

Set the variable in the rc that launches the playground zsh, **before** the
fork's `ash.zsh` is sourced. The C builtin spawns the bridge as a child, so the
bridge and the ash loop inherit the exported value:

```sh
# rc used to launch the playground zsh
export ASH_TURNS=3
export ASH_ASK_TIMEOUT=180      # total builtin wait must cover all turns
source "$HOME/Desktop/code/ash/ash/ash.zsh"
```

Then issue one multi-step ask, either through the `Ctrl-X a` widget or as a
direct call:

```sh
ash-ask '? In scratch/note.txt, add a line called SECOND, then add a line called THIRD, then report the line count and stop.'
```

For a one-off shim call, prefix the command instead of editing the rc:

```sh
ASH_TURNS=3 ash-ask '? In scratch/note.txt, add SECOND, then THIRD, then report the line count and stop.'
```

Expected evidence that the loop actually ran multiple turns:

- the sink `agent_query` row has `"turns": 3`;
- the session transcript has `agent_turn_start` and `agent_turn_end` rows for
  each turn, and action/reply/exec rows carry a `turn` field;
- there is exactly one `agent_done` row with `reason` `done` or `max-turns`;
- stdout has one `ash_done turns=N max_turns=3 reason=...` line.

If the sink still says `"turns": 1`, `ASH_TURNS` is not present in the bridge
process environment. Check `echo "$ASH_TURNS"` in the same shell before
pressing Enter; unset or empty means the one-turn default stays in force. The
builtin's total wait is `ASH_ASK_TIMEOUT`, so raise it to cover the turns; the
per-turn provider budget should be divided out of that total.

In multi-turn mode the agent emits one canonical `ash_reply` block after the
last turn instead of one reply line per turn. What the block contains depends
on debug mode (see `.ashrc` below; `ash_debug on` or `ASH_DEBUG=1`, OFF by
default).

Normal mode shows the query's result in chronological order: each reply when
it was given and each executed command's `> command` line, with no internal
tags, no exit codes, no turn counts and no stop reasons:

```
3 scratch/note.txt
the line count is 3
```

Debug mode exposes the full detail for diagnosis: numbered commands with their
own exit codes, the stop line and an audit summary:

```
[ash executed] 3 command(s), in order:
1. echo FOURTH >> scratch/note.txt
   exit=0 (ok)
2. echo FIFTH >> scratch/note.txt
   exit=0 (ok)
3. wc -l scratch/note.txt
   exit=0 (ok)
   3 scratch/note.txt
[ash done] turns=2 reason=done
[ash debug] turns=2/2 reason=done proposals=3 executed=3 denied=0 duplicates=0
```

Only the debug summary line uses the `[ash executed]` header, so the bridge's
duplicate-header guard cannot drop later commands. Debug output lines are
indented so its duplicate-detail guard cannot drop them. The first `ash_reply`
is this whole block; in normal mode the block contains the last command's
output, so the bridge relays it verbatim rather than composing its own summary.
The tagged `ash_done` line stays machine-facing in both modes: the bridge
relays it, the pane never shows it. One Enter therefore leaves one persistent
block with correctly paired results. One-turn callers keep their original
per-reply lines.

#### Intermediate replies in the C loop

The shipped C loop adds a display event as soon as a `reply:` action is
accepted, with the cleaned text. Replies are therefore shown in the pane in
the order the model produced them, interleaved with the `> command` lines
that follow in later turns. At finalization the final answer is added only
when it is not already the most recently displayed reply, so an unchanged
final is not shown twice. One copy per distinct reply text is kept. The
`agent_reply` transcript rows are unchanged and still carry every turn for
audit.

Protocol markup that a model leaks into its own answer is display hygiene
only. The same pass cleans `agent_reply` display text and `agent_action`
bodies before they reach a display surface; `agent_action` audit rows carry
the cleaned text. The pane drops whole lines beginning
with `reply:`, `propose:`, `state:` or a bare `done`, cuts XML-like closing
tags including harness ids such as `</parameter:6124c78e>`, cuts a trailing
boolean tag such as `propose: true`, and cuts a protocol-like fragment that a
harness-tag cut exposes. Prose that merely mentions propose is left alone,
answer text and line order stay intact, and a reply that becomes empty is not
shown at all while earlier replies with real content are still shown. The raw
`agent_reply` row, the provider messages array and the executed command bytes
are untouched, so propose commands and heredoc bodies stay byte-exact and this
adds no policy, classification, confirmation or refusal.

A run that reported a value in one turn and then ended with an unrelated
final instruction shows both lines, with the earlier answer preserved:

```
> cat sub/data.txt
the value in sub/data.txt is 42
Use commas, semicolons, colons or plain sentences. Never use em dashes.
```

Normal mode shows every reply line plus each `> command` line, with no exit
codes, turn counts or stop reasons. Debug mode keeps the same reply order and
adds per-command exit codes, the `[ash done]` stop line and the `[ash debug]`
summary. No new keyword, policy decision, confirmation or refusal was added.
`ASH_NO_INSTRUCTIONS` still keeps the exact old system element and wire body
when a run emits no reply.

#### Mandatory final reply after a tool call

A `done` in the same reply that ran one or more commands is not treated as a
finished answer. The model still owes a final reply, so the loop forces one
more provider turn. That turn is an ordinary provider turn: its reply, exec
and `done` actions are parsed and handled exactly like any other turn. If it
gives a final reply with `done` and runs no command, the loop stops there with
`reason=done`. If it runs more commands, those run and another final pass is
required after the last tool call. This is the n+1 rule: every turn that ends
on a tool call gets one more turn to state the result.

The forced pass is appended to the ordered `messages` array as a USER element
after the turn's own assistant, tool and dynamic-instruction elements:

```
The previous turn ran commands. You must now give the final reply with no further tools.
```

Nothing earlier in the array is rewritten, so the cacheable prefix stays byte
identical. This is a note in the user data, not a new system instruction, a
keyword request classifier, a confirmation or a refusal. The system element is
unchanged.

Each detected final pass writes a `final_pass_required` transcript event with
the turn number, a 1-based `pass` count and `granted: true` or `false`. The
count of forced passes is bounded by `ASH_FINAL_PASS_MAX` (8, defined in
`Src/ash_port.h`). When a ninth final pass is demanded, no note is appended,
the loop stops with `reason=final-pass-limit`, and the denied event plus the
`agent_done` record are still audited. An explicit `ASH_TURNS` bound does not
cut off a pending final pass: the extra call still happens so a tool call is
never the last thing the agent said.

Every command runs in the foreground to completion. There is no background
job, shell id, output file or later completion notification, and no turn ends
with reason `backgrounded`. A `done` with no final reply after work ran also
forces a final-reply pass, so a read alone cannot end the task silently.

This fixes a real failure: a model said "Finding the color-reporting skill",
ran a `find`, emitted `done` in that same reply and ended with no final answer.
The forced pass makes it state the result instead.

#### Ungrounded no-command replies

A reply that only reports that no command ran is not an answer to a query that
needs command output. When a stock non-answer such as "Understood, no command
ran this turn" or "ready for the next request" arrives and no command ran in
that turn, the loop does not accept it as final, does not use it as the final
reply and does not show it on the pane. It appends one USER note after the
turn's own elements:

```
No command ran in the previous turn. Run a command and give a reply grounded in its output. A status line such as 'no command ran this turn' is not an answer. Emit done only after the answer is stated.
```

One `grounding_pass_required` event records the turn, a 1-based `pass` count
and `granted`. The budget is `ASH_GROUNDING_PASS_MAX` (4, defined in
`Src/ash_port.h`), separate from the final-reply budget. When the cap is
reached, the denied event is audited and the loop stops with
`reason=grounding-pass-limit` instead of spinning. A real answer in the same
turn, or any command in that turn, clears the debt. This is loop acceptance,
not query classification: no keyword gate, policy layer or confirmation was
added, and an ordinary short reply to a question that needs no command is
still accepted.

Consecutive identical replies are collapsed to one pane line. The drop is
audited as a `reply_collapsed` event with `text`, `turn`, `acted:false` and
`collapsed:true`, never emitted as another user-facing reply. The first
occurrence is kept at its original position; later duplicates add no display
event and no second `agent_reply` row.

## Orch agent mode

`orch spawn NAME CWD BRIEF --type ash` creates a tmux window running a plain
ash shell agent. The orchestrator writes a `.zshrc` that enables the agent,
then its start-check waits for the prompt and delivers the brief as plain
text, with no `ash-call-agent` wrapper: the ash path types it into the pane,
the opencode path uses the prompt API with a tmux send-keys fallback. The
brief adds the finish footer, so the agent reports with `orch done NAME
"<result>"`. `ORCH_DEFAULT_TYPE` sets the spawn default; `--type opencode` opts out.

An ash spawned this way loads the same standing instructions as any other
ash agent turn. Global scope loads `~/.config/opencode/AGENTS.md` when it is
the first non-empty global file, with `AGENTS.override.md` taking precedence.
Project scope then loads `AGENTS.md` or `CLAUDE.md` from the current directory
outward, with `AGENTS.override.md` first in each directory. Setting
`ASH_INSTRUCTION_ORDER=codex` changes only that order to root down to the
current directory. After a turn, dynamic discovery also adds instruction files
from paths seen in the exact commands that ran. See the instruction sections
above for precedence, budgets and deduplication.

The env knobs used here are short and factual:

- `ASH_AGENT_ENABLED`: owner opt-in gate for the agent path.
- `ASH_AGENT_MODEL`: model spec, ahead of `.ashrc` and the built-in default.
- `ASH_LEVEL`: level label `L0` through `L3`; every level executes proposals.
- `ASH_NO_INSTRUCTIONS=1`: keep the original system element, no loaded files.
- `ASH_NO_DYNAMIC_INSTRUCTIONS=1`: disable discovery from executed commands.
- `ASH_INSTRUCTION_FALLBACKS`: extra project file names, colon separated.
- `ASH_INSTRUCTION_ORDER=codex`: root down project order.

## No policy layer

The shipped C loop has no policy layer and no keyword policy. `Src/ash_agent.c`
does not call `Src/ash_policy.c`: it does not classify risk, score commands by
keyword, gate on level or trigger, count attempts, or confirm anything. The
file is still linked for build stability but is dead code. `Src/ash_port.h`
keeps its declarations only for that reason.

Every proposal the model emits is executed byte-for-byte. The only non-keyword
mechanisms are bounds and loop guards:

- exact-command duplicate suppression, audited with `duplicate:true`, so an
  already executed command is not run a second time and is never completion;
- the per-call `ASH_AGENT_TIMEOUT` and the command output caps;
- the bounded prior-session window and byte-stable messages array;
- the optional `ash_turns` bound, and the owner's `ASH_AGENT_ENABLED` opt-in
  switch for the agent path.

The loop stops only on `done`, a provider error, a duplicate stall with no
pending work, the explicit bound, or an owner interrupt. Query text is never
inspected to decide what the agent may do. A task such as `commit this` or
`clean this up` is not classified and is not stopped after a single read.

## Real text, no redactor

The shipped C loop has no redactor. `Src/ash_redact.c` is no longer linked into
`Src/zsh` or the unit harness. Its source stays in the tree only because
deleting the file would disturb the build for no gain. Tool command and output
text, transcript fields, display text and every element of the provider
`messages` array carry the real bytes. The only transformations left are the
explicit output caps and the no-typographic-dash rule.

The reason is a real failure, not a preference. The old redactor replaced any
slash or hyphen token of 24 or more characters with `[REDACTED]`, so ordinary
absolute paths were mangled before the model saw them. Shell agents then read
a different brief from the one on disk, doubted files they had just written,
and looped on `od`, `base64` and `sudo`. See
`~/Desktop/notes/orchestrator/ash-shell-agent-quirks.md`, failures 2, 3 and 4.
A path is data the agent must be able to read back exactly; losing it costs
more than the theoretical benefit of hiding a secret-shaped token.

What is deliberately unchanged: the 8192 char stored and 1024 char live output
caps, the 48 element / 131072 char prior window, byte-stable text-only wire
bodies, protocol parsing, provider recovery, foreground command execution,
multimodal parts and standing-instruction loading. No policy, keyword
classification, confirmation or refusal was added. Config API keys still live
only in the `Authorization` header and are never printed or logged. The Python
reference CLI keeps its own `src/redact.py` behavior; no Python file was changed
by this work.

## Execution

In the shipped C agent, a parsed `propose:` is executed directly:

1. the exact bytes are parsed and run by zsh in the owner's own process,
   preserving heredoc indentation, so `cd`, `export`, aliases, functions and
   shell options persist and the prompt redraws from the new state;
2. an `ash_exec` display line is produced;
3. an `agent_exec` transcript row is written with `acted:true`, `exit_code`
   and real output text, with no decision or risk field;
4. an exact repeat is suppressed as a duplicate and audited, not executed.

A non-zero exit is recorded with `acted:true` and the real exit code. It is
never retried implicitly. There is no `deny` path and no level that refuses a
proposal.

`ash-confirm` is no longer the execution path. It survives as an optional
manual replay tool for pending records that were never auto-executed; ids that
already ran are refused. See `docs/confirm.md`.

## .ashrc configuration

`.ashrc` is the official ash config file: a small zsh-syntax file of
`ash_*` builtin-style lines that ash reads directly (nothing is executed).
When the fork grows real `ash_*` builtins, the same file works unchanged as
sourced shell config. A ready-to-copy sample ships at
`config/ashrc.sample`.

Search order, later entries overriding earlier ones:

1. `~/.ashrc` — user defaults;
2. `./.ashrc` — project-local overrides, merged on top;
3. `ASH_*` environment variables — explicit, bounded overrides;
4. built-in defaults — provider `opencode`, model `opencode-go/glm-5.3#high`,
   level L1, debug off. Turn default: one turn for the Python reference CLI,
   unlimited for the shipped C agent.

`ASH_RC=/path/to/file` replaces the discovery with that one file. Recognised
lines (quoted or bare values, `#` comments allowed):

```sh
ash_provider "opencode"          # official provider, direct calls (default)
ash_model "opencode-go/glm-5.3#high"
# ash_turns 2                    # optional bound 1..500; absent/0/inf/unlimited means no cap
# ash_level L2                   # intervention level L0..L3
# ash_debug on                   # debug mode; ASH_DEBUG=1 overrides
# ash_compact_chars 100000        # byte threshold, 1000..4000000; 0 = off
# ash_compact_keep_turns 2        # newest complete turns kept structurally, 1..8
```

Compaction is on by default at 100000 chars, just under the 131072 char prior
window, so the bounded index replaces the silent drop rather than racing it.
`ASH_COMPACT_CHARS` and `ASH_COMPACT_KEEP_TURNS` override the rc values. The
token threshold remains a recorded tie and is not shipped: the C loop has no
tokenizer or provider usage signal to calibrate one against.

`ash_provider "opencode"` selects the official provider: direct HTTPS calls to
the opencode-go endpoint using the stored opencode credential. It is
first-class and documented, not a fallback and not the `opencode run` CLI
wrapper. `ash_provider "cli"` (or `ASH_PROVIDER_MODE=cli`) selects that wrapper
explicitly; `direct` remains an accepted alias of `opencode`.

Debug mode is OFF by default. Normal mode shows only the query's result in the
pane; debug mode (`ash_debug on`, `ASH_DEBUG=1` or `--debug`) additionally
exposes turn counts, the stop reason, per-command exit codes and the
`[ash debug]` audit summary for diagnosis.

## Config (env vars)

```sh
# Identity / storage
export ASH_SESSION="ash-$(date +%Y%m%d)-$$"
export ASH_SESSIONS_DIR="$HOME/.local/state/ash/sessions"
export ASH_TRANSCRIPT_DIR="$HOME/.local/state/ash/sessions"
export ASH_RC=""                 # optional: one explicit .ashrc file

# Provider: the official 'opencode' provider is the default (see .ashrc).
# ASH_PROVIDER_MODE accepts opencode (default) or cli.
# export ASH_PROVIDER_MODE=cli
# Model: ASH_AGENT_MODEL beats the .ashrc ash_model line.
# export ASH_AGENT_MODEL="opencode-go/glm-5.3#high"
# Direct-call auth: OPENCODE_API_KEY wins, else the opencode credential store
# (~/.local/share/opencode/opencode.db, owner-only 0600) is read at runtime.
# export OPENCODE_API_KEY="..."
# export ASH_OPENCODE_DB="$HOME/.local/share/opencode/opencode.db"
# Endpoint override for the direct client, if ever needed:
# export ASH_DIRECT_BASE_URL="https://opencode.ai/inference/go/openai/v1"
export ASH_AGENT_TIMEOUT=120
export ASH_OFFLINE=1          # refuse every remote call

# Bounded context
export ASH_CONTEXT_TURNS=20
export ASH_PROMPT_MAX_CHARS=12000
# export ASH_COMPACT_CHARS=100000     # assembled-vector byte threshold; 0 off
# export ASH_COMPACT_KEEP_TURNS=2      # newest complete turns kept structurally

# Standing instructions: 1 keeps the original system element with no loaded files
# export ASH_NO_INSTRUCTIONS=1
# opencode order is the default; codex loads project files root down to cwd
# export ASH_INSTRUCTION_ORDER=codex
# extra project fallback names, colon separated, after the built-in CLAUDE.md
# export ASH_INSTRUCTION_FALLBACKS=TEAM_GUIDE.md:EXTRA_GUIDE.md
# global Codex home override; defaults to $HOME/.codex
# export CODEX_HOME=$HOME/.codex

# Agent loop: 1 turn by default, up to 8 (CLI --turns overrides, .ashrc next)
export ASH_TURNS=1

# Level label only; every level has full execution authority
export ASH_LEVEL=L1           # L0..L3 all execute; defaults to L1 when unset

# Debug mode: OFF by default (also .ashrc ash_debug, CLI --debug)
export ASH_DEBUG=0
```

The direct provider reads the stored opencode credential at runtime with
owner-only permission checks; it never prints, logs or stores a key. The CLI
wrapper fallback inherits whatever auth the `opencode` CLI has configured.

Commands have no background path. A `propose:` runs in the foreground through
`ash_run_command`. In the zsh binary this is zsh's own `execode()` in the
owner's process with bounded temp-file output capture, not a forked child, so
no job id or notification is created. The standalone C harness keeps the
`/bin/sh -c` fallback with `ASH_AGENT_TIMEOUT` as its bound. The turn waits for
the real exit code and output and cannot end with reason `backgrounded`. A
failed provider call is first retried on the unchanged
message array, then gets at most two bounded recovery attempts that each add a
USER note and a `provider_recovery` event; the budget is capped at 60 seconds.

## Verify

```sh
python3 -m unittest tests.test_ash_agent -v        # fake provider + fake runner
python3 -m unittest tests.test_ash_multi_turn -v   # self-stop, bound, gate, audit
python3 -m unittest tests.test_ash_config -v     # .ashrc contract and debug flag
python3 -m unittest tests.test_ash_provider -v   # direct client framing, secrets
python3 -m unittest tests.test_ash_shell -v        # ASH_TURNS pass-through
python3 -m unittest discover -s tests -v
./ash/same-shell-test.sh ./Src/zsh   # real interactive pty: cwd/export persist
python3 src/e2e_harness.py                    # offline replay, recording runner
python3 src/ash_agent.py --session test --print-prompt
```

Tests inject a fake provider and a recording runner, and patch
`subprocess.run`, `subprocess.Popen`, `subprocess.call`,
`subprocess.check_output`, `os.system` and `os.popen` to fail if anything tries
to use the host shell. They assert that every proposal executes at every level
with `acted:true` and no decision or risk field, that an exact duplicate is
suppressed as a loop guard, that `commit this` and other previously unmatched
query texts are not stopped early, and that redaction covers the exec line and
its output. The e2e harness injects a recording runner so fixture commands are
never run on the host; an `agent_exec` row with `acted:true` is expected for
every admitted proposal at every level.
Destructive commands are proven only inside the disposable VM.
