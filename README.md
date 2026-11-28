# ash

A shell that knows when to stop being a shell.

`ash` is my attempt at a zsh/bash-like shell with a tiny local router in front of it. You type a line. If it looks like a command, it runs — immediately, with no model in the way. If it looks like something you *mean* rather than something you *type*, it goes to a coding agent instead. Everything you type, every command's output, and every agent reply land in one turn-by-turn transcript, so the agent sees what actually happened on the machine instead of a sanitised summary.

This is an independent experiment, not a feature of mAGI. If it turns out good, it may become mAGI's default shell. If it doesn't, it stays a separate repo with a good idea in it.

## Why I want this

The terminal is where I do real work, but the moment I need an agent I have to change modes: explain context, paste output, restate what I already ran. Warp, Copilot CLI, ShellGPT, aichat and Atuin each cover a piece of this, but none of them make shell history the agent's transcript with a tiny local router deciding per line.

The shape I want:

- A **very small, very fast model runs locally** and classifies each line as `command`, `query`, or `mixed`. It sees every keystroke, so it never leaves the machine.
- Commands take the **fast path**. No latency, no model call, no surprise.
- Natural language goes to an agent with full, unrestricted access to the base shell. It can run commands, or answer with text that appears as a tagged reply.
- Nothing is silent. If a command fails on syntax or isn't found, the agent can propose the intended version. Semantic failures don't get auto-retried — I ask for those.
- A `.ashrc` — really `.zshrc` plus a few `ash_*` additions — controls the router level, the agent, the inference provider, the transcript window, and the waterfall. Different intervention levels make it useful to people who want different amounts of help.
- The transcript is turn-by-turn. Tool calls are redacted once the turn finishes. What remains is either a command's output or an agent's reply. The agent always sees the current directory and enough state to work with, but it can't silently mutate my shell.

The hard part is the router. If it hijacks `git st` once, the whole thing is dead. So the design bias is: default to the shell, route to the agent only when the line is unmistakably natural language or explicitly marked with `?`. `!` forces the shell. Low confidence asks, never guesses.

The router is **English-only**. Non-English lines are labelled `out_of_scope`: kept for audit, never trained on, never counted as misses.

## Where it is right now

This is early. There is no shell patch yet and no agent execution yet. What exists is the router pipeline and the evidence that it can work:

- 42,247 redacted commands extracted from real agent tool calls, and 604 real English voice utterances as the query class.
- A rules + Naive-Bayes baseline: false positives **5/105,428 (0.005%)**, far inside the <0.5% budget.
- A small hashed logistic-regression fallback for low-confidence English lines (`src/tinylm.py`, 166 KB, stdlib-only): 58.1% → 98.4% on the low band, p99 under 1 ms.
- A local stress harness that simulates 24 hours of typing in a few seconds with zero model calls per line.
- 21 tests passing.

These are small-numbers results; the eval set is small. They are enough to justify the next step, not to declare victory. `PLAN.md` has the honest chronology, `docs/tinylm.md` has the model comparison, and `LABELING.md` has the rules for turning lines into training data.

## Try it

```sh
cd ~/Desktop/code/ash
python3 src/ingest.py --inventory                    # read-only history inventory
python3 src/ingest_voice.py                          # rebuild English query corpus
python3 src/ingest_agent_transcripts.py              # rebuild command corpus
python3 src/baseline.py --train data/synthetic_seed.jsonl --eval-split 0.25
python3 src/tinylm.py --benchmark                    # classical vs tiny fallback
python3 src/stress.py --hours 24 --rate 5000         # simulated campaign -> data/stress-report.md
python3 src/bench.py --model models/router-v0.json --n 500
python3 -m unittest discover -s tests -v
```

Everything runs on CPU, with no dependencies for the core path. Nothing here executes the commands it reads.

## Intervention levels

| Level | Name | Behaviour |
|-------|------|-----------|
| L0 | shell-only | Router off. Sigils still pass through literally. |
| L1 | conservative (default) | Only `?` or unmistakable English NL routes to the agent. Low confidence asks. |
| L2 | balanced | L1 plus syntax/not-found fallback to the agent. Destructive actions confirm. |
| L3 | adventurous | L2 plus up to two repair attempts, including semantic misses. |

`? something` forces the agent. `! something` forces the shell.

## Layout

```
README.md       this file
PLAN.md         chronology, gates, phases beyond the router
LABELING.md     how to label lines and levels
docs/tinylm.md  tiny-model research and measured comparison
src/            schema, redaction, ingest, baseline, tiny model, stress harness
data/           redacted corpora and stress report
models/         versioned router artifacts
tests/          unittest suite
config/         example .zshrc additions
```

## Rules I am holding to

- The router stays local. No typed text leaves the machine through it.
- Shell is the default. False positives are the binding constraint, not raw accuracy.
- Secrets are redacted before anything is written to `data/`.
- The transcript is turn-by-turn; tool calls do not become a permanent log.
- The agent proposes state changes; it does not silently mutate the shell.
- Upstream zsh stays integrable: this should be a small rebaseable patch set, not a fork I have to maintain forever.

The current phase is router validation. Once the numbers hold on real typing, the next work is the transcript sink, the `.zshrc` additions, and the custom agent loop/session.
