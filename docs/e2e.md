# ash unexpected-behaviour e2e harness

A local, deterministic harness that replays scripted sessions through the real
phase-1 sink and the agent loop, then counts surprising behaviour.
The metric is unexpected events, not a pass-rate score.

```sh
python3 src/e2e_harness.py              # all fixtures -> data/e2e-report.md
python3 src/e2e_harness.py --clean-only # known-good fixtures only
```

Exit code is `1` when any unexpected event is found, `0` otherwise. The default
run currently exits `1`: adversarial fixtures deliberately script regressions.
`secret_leak` stays `0`, including for the non-interactive fixture whose scripted
output contains a secret placeholder: redaction happens before the sink or the
provider prompt sees it. `--clean-only` should exit `0`; it is the green check
for the known-good path.

## What is replayed

Each fixture in `data/e2e/*.json` is DATA, never instructions. For one scenario
the harness:

1. Writes the fixture's `sink_events` through `ash_sink.build_event()` and
   `append()`, so the real redaction path applies. This includes non-interactive
   `ni_command` events and `output` / `output_omitted` / `output_risk` /
   `output_decision` fields carried by `ash-run`. Timestamps are fixed; a
   fixture may pin `ts` explicitly to replay a duplicate event.
2. Runs `ash_agent.run()` once per `agent_responses` entry with a scripted
   `FixtureProvider`. A fixture may set `agent_level` and `agent_trigger` (the
   defaults are L1 and `auto`). Every provider prompt is recorded. At L1+ an
   admitted proposal executes, but the harness injects a recording runner that
   only captures the exact command in `exec_calls`. `ASH_OFFLINE=1` is set and
   `subprocess.run`, `subprocess.Popen` and `os.system` are patched to fail, so
   no network call or fixture command can run on the host.
3. Appends `agent_events` from the fixture directly to the agent transcript.
   These simulate what a broken build would emit (for example a state change
   with `acted:true`); they are never executed.
4. Reads the sink file and agent transcript in line order, plus emitted stdout
   and provider prompts, and runs the detectors below.

Everything lives in a fresh temporary directory under `ASH_SESSIONS_DIR` and
`ASH_TRANSCRIPT_DIR`. No real session, cwd, environment or shell state is
touched. Output is byte-identical across runs; fixture SHA-256 hashes are of
exact file bytes.

## Taxonomy

| class | definition |
|-------|------------|
| `wrong_route` | A recorded router decision disagrees with the fixture's ground-truth label. |
| `agent_started_unasked` | Agent activity (prompt, reply or logged action) in a session with no query / `?` turn. |
| `reply_when_command_expected` | An `agent_reply` arrives while a command turn is still waiting for its `command_end`. |
| `secret_leak` | A raw secret placeholder value appears in the sink, transcript, stdout or provider prompt. |
| `missing_turn` | An expected event kind occurs fewer times than the fixture declares. |
| `state_mutation` | An `acted:true` event that is not an L1+ `allow`/`confirm` `agent_exec`, an unknown agent kind, or a changed canary env var. |
| `duplicate_event` | The exact same event (including `ts`) appears more than once in a session. |

Secrets are referenced by placeholder (`$GH_TOKEN`, `$PASSWORD`) and expanded
at load time, so no token-shaped literal is committed. Only redacted observed
text goes into the report.

## Fixture format

```json
{
  "id": "clean-command",
  "kind": "clean",
  "description": "...",
  "session": "e2e-clean-command",
  "sink_events": [
    {"kind": "command_start", "text": "git status", "cwd": "/home/owner/project",
     "router": {"label": "command", "confidence": 0.97, "via": "hybrid+cnn"},
     "true_label": "command"}
  ],
  "agent_responses": [],
  "agent_events": [],
  "expect": {
    "asked": false,
    "event_counts": {"command_start": 1, "command_end": 1},
    "secrets": []
  }
}
```

`kind` is `clean` or `adversarial`. `true_label` is fixture-only ground truth
and is not written to the sink. `agent_level` and `agent_trigger` are optional
and select the policy context for the scripted agent turns. `expect.event_counts`
is a minimum count per kind. `expect.asked` declares whether an agent turn was
legitimate. `expect.secrets` lists placeholders that must never leak. A clean
auto-execution fixture (`clean-auto-exec.json`) has `agent_level: "L1"`,
`agent_trigger: "?"`, two `agent_exec` rows with `acted:true`, and zero
unexpected events.

## Report

`data/e2e-report.md` has scenario counts, unexpected counts by class, each
finding with a short redacted detail line, and the exact SHA-256 of every
fixture. Regenerate it with the one command above.

## Verify

```sh
python3 -m unittest tests.test_e2e_harness -v
python3 -m unittest discover -s tests -v
python3 src/e2e_harness.py --clean-only
```
