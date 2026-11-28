# ash — a shell-first zsh with a tiny local router

Independent project (not a mAGI feature). See `PLAN.md` for the full plan and
`LABELING.md` for how to label training data.

## Status: phase 0/1 — pipeline runs, no shell patching, no agent execution

What exists today:

- `src/schema.py` — JSONL data schema (`text`, `label`, `source`, …).
- `src/redact.py` — secret redaction; runs before anything is written to `data/`.
- `src/ingest.py` — read-only inventory of local bash/zsh history; writes only
  redacted, capped, unlabeled samples for later labeling. Never executes anything.
- `src/baseline.py` — stdlib-only rules + Naive-Bayes classifier; trains and
  evals on the synthetic seed so the pipeline runs end-to-end with no
  dependencies. Saves `models/router-v0.json`.
- `src/bench.py` — latency bench (p50/p99 per-line routing time).
- `data/synthetic_seed.jsonl` — tiny hand-written seed corpus (60 lines).
- `tests/` — `unittest` suite (`python3 -m unittest discover -s tests -v`).

## Quickstart (no dependencies, CPU only)

```sh
cd ~/Desktop/code/ash
python3 src/ingest.py --inventory            # read-only: counts history lines
python3 src/ingest.py --sample 200           # writes redacted data/samples_unlabeled.jsonl
python3 src/ingest_voice.py                  # builds data/voice_queries.jsonl from voice transcripts
python3 src/baseline.py --train data/synthetic_seed.jsonl --eval-split 0.25
python3 src/stress.py --hours 24 --rate 5000 # simulated 24h campaign -> data/stress-report.md
python3 src/bench.py --model models/router-v0.json --n 500
python3 -m unittest discover -s tests -v
```

## Intervention levels (default: L1 conservative)

| Level | Name | Behaviour |
|-------|------|-----------|
| L0 | shell-only | Router off. `?`/`!` sigils still honored as literal text passthrough. |
| L1 | conservative (default) | Only explicit `?` prefix or very-high-confidence NL → agent. Low confidence → one-line confirm, never silent agent. |
| L2 | balanced | L1 + syntax/not-found failures may fall back to agent (confirm if destructive). |
| L3 | adventurous | L2 + up to 2 agent repair attempts incl. semantic misses; still confirms destructive/outward actions. |

Sigils (all levels): `? <text>` forces agent, `! <cmd>` forces shell.

## Layout

```
PLAN.md  LABELING.md  README.md
src/     data/  tests/  config/  models/
```

## Guardrails for this phase

No shell patching, no agent execution, no external posting, no credentials.
History is read, never executed. Secrets are redacted before any sample is written.
