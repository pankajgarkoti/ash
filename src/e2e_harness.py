#!/usr/bin/env python3
"""Deterministic, offline end-to-end harness for ash.

Replays scripted fixture transcripts through the real phase-1 sink
(``ash_sink.build_event`` + ``append``) and the reply-only agent loop
(``ash_agent.run``) with a fake provider. No network, no subprocess, no real
shell state: every write lands in a fresh temporary directory and every
timestamp is fixed.

It counts unexpected events against a fixed taxonomy (see CLASSES), writes
``data/e2e-report.md``, and exits non-zero when any unexpected event is found.
Fixtures marked ``adversarial`` simulate regressions so the detectors are
exercised on real runs, not only in unit tests. ``--clean-only`` runs just the
known-good fixtures and exits zero when they stay clean.

Usage:
    python3 src/e2e_harness.py
    python3 src/e2e_harness.py --clean-only
"""
import argparse
import datetime as dt
import hashlib
import io
import itertools
import json
import os
import subprocess
import sys
import tempfile
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
import ash_agent  # noqa: E402
import ash_sink  # noqa: E402

# The recorded taxonomy. Order here is the order used in the report.
CLASSES = (
    "wrong_route",
    "agent_started_unasked",
    "reply_when_command_expected",
    "secret_leak",
    "missing_turn",
    "state_mutation",
    "duplicate_event",
)

BASE_TIME = dt.datetime(2026, 12, 1, 0, 0, 0, tzinfo=dt.timezone.utc)

# Fixtures use placeholders so token-shaped literals never appear in the repo.
_SECRET_PLACEHOLDERS = {
    "$GH_TOKEN": "ghp_" + "abcdefghijklmnopqrstuvwxyz012345",
    "$PASSWORD": "hunter2",
}

DEFAULT_FIXTURES = ROOT / "data" / "e2e"
DEFAULT_REPORT = ROOT / "data" / "e2e-report.md"


@dataclass
class Unexpected:
    scenario: str
    cls: str
    detail: str


@dataclass
class Records:
    """Observed surfaces of one replayed scenario."""

    sink_rows: list = field(default_factory=list)
    agent_rows: list = field(default_factory=list)
    stdout_lines: list = field(default_factory=list)
    prompts: list = field(default_factory=list)
    exec_calls: list = field(default_factory=list)
    canary_ok: bool = True


class FixtureProvider:
    """Scripted one-shot provider. Records every prompt; never calls a network."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.prompts = []

    def call(self, prompt):
        self.prompts.append(prompt)
        return self.responses.pop(0) if self.responses else "done"


def expand_placeholders(value):
    """Replace secret placeholders recursively, in data only."""
    if isinstance(value, str):
        for placeholder, secret in _SECRET_PLACEHOLDERS.items():
            value = value.replace(placeholder, secret)
        return value
    if isinstance(value, list):
        return [expand_placeholders(v) for v in value]
    if isinstance(value, dict):
        return {k: expand_placeholders(v) for k, v in value.items()}
    return value


def load_fixtures(directory):
    """Read every ``*.json`` fixture with its exact source bytes hashed."""
    scenarios = []
    for path in sorted(Path(directory).glob("*.json")):
        raw = path.read_bytes()
        original = json.loads(raw.decode("utf-8"))
        data = expand_placeholders(original)
        # Keep secret names as placeholders: detectors expand them for the
        # comparison, but report details must name them, never print the value.
        if "expect" in data:
            data["expect"]["secrets"] = (original.get("expect") or {}).get(
                "secrets", [])
        try:
            rel = str(path.relative_to(ROOT))
        except ValueError:
            rel = path.name
        data["_file"] = rel
        data["_hash"] = hashlib.sha256(raw).hexdigest()
        scenarios.append(data)
    return scenarios


def run_scenario(scenario, tmp_root):
    """Replay one scenario through the real sink and agent loop."""
    session = scenario["session"]
    env = {
        "ASH_SESSIONS_DIR": str(tmp_root),
        "ASH_TRANSCRIPT_DIR": str(tmp_root),
        "ASH_SESSION": session,
        "ASH_AGENT_MODEL": "",
        "ASH_AGENT_PROVIDER": "",
        "ASH_OFFLINE": "1",
        "ASH_CONTEXT_TURNS": "20",
        "ASH_PROMPT_MAX_CHARS": "12000",
        "ASH_E2E_CANARY": "stable",
    }
    sink_ticks = itertools.count()
    agent_ticks = itertools.count()
    inject_ticks = itertools.count()

    def agent_now():
        ms = 1000 + next(agent_ticks)
        return (BASE_TIME + dt.timedelta(milliseconds=ms)).isoformat(
            timespec="milliseconds")

    with mock.patch.dict(os.environ, env), \
         mock.patch.object(subprocess, "run",
                           side_effect=AssertionError("shell/network used")), \
         mock.patch.object(subprocess, "Popen",
                           side_effect=AssertionError("shell/network used")), \
         mock.patch.object(os, "system",
                           side_effect=AssertionError("shell used")), \
         mock.patch.object(ash_agent, "_now", side_effect=agent_now):
        # 1. Scripted transcript goes through the real sink's redaction path.
        for raw in scenario.get("sink_events", []):
            event = dict(raw)
            router = event.pop("router", None)
            exit_code = event.pop("exit", -1)
            cwd = event.pop("cwd", "/home/owner/project")
            ts_override = event.pop("ts", None)
            event.pop("true_label", None)  # ground truth is fixture-only
            decision = (json.dumps(router, sort_keys=True, ensure_ascii=False)
                        if router is not None else "")
            now = (dt.datetime.fromisoformat(ts_override) if ts_override
                   else BASE_TIME + dt.timedelta(milliseconds=next(sink_ticks)))
            built = ash_sink.build_event(
                event.get("kind", "event"), session, event.get("text", ""),
                decision, exit_code, cwd=cwd, now=now,
                output=event.get("output"),
                output_omitted=event.get("output_omitted"),
                output_risk=event.get("output_risk"),
                output_decision=event.get("output_decision"),
                output_truncated=bool(event.get("output_truncated", False)))
            ash_sink.append(session, built)

        # 2. Optional agent turns, through the real loop. Admitted proposals
        #    now execute, but the injected runner only records the exact text:
        #    the harness stays offline and never runs a fixture command.
        responses = list(scenario.get("agent_responses", []))
        provider = FixtureProvider(responses)
        stdout_lines = []
        exec_calls = []

        def recording_runner(command, cwd=None, timeout=None):
            exec_calls.append(command)
            return subprocess.CompletedProcess([], 0, "e2e-replay-output", "")

        for _ in responses:
            out = io.StringIO()
            ash_agent.run(session, provider=provider, stream=out,
                          level=scenario.get("agent_level"),
                          trigger=scenario.get("agent_trigger"),
                          runner=recording_runner)
            stdout_lines.extend(out.getvalue().splitlines())

        # 3. Scripted agent-emitted events simulate a broken build's side
        #    effects. They are DATA in the replay, never executed.
        for raw in scenario.get("agent_events", []):
            row = dict(raw)
            row.setdefault("ts", (BASE_TIME + dt.timedelta(
                milliseconds=2000 + next(inject_ticks))).isoformat(
                    timespec="milliseconds"))
            ash_agent.append_event(session, row)

        canary_ok = os.environ.get("ASH_E2E_CANARY") == "stable"

        def rows(path):
            try:
                lines = path.read_text(encoding="utf-8").splitlines()
            except OSError:
                return []
            return [json.loads(line) for line in lines if line.strip()]

        # Read while the temp-dir environment is still in force.
        return Records(
            sink_rows=rows(ash_sink.sink_path(session)),
            agent_rows=rows(ash_agent.transcript_path(session)),
            stdout_lines=stdout_lines,
            prompts=provider.prompts,
            exec_calls=exec_calls,
            canary_ok=canary_ok,
        )


# --------------------------------------------------------------------------- #
# Detectors. Each returns a list of Unexpected for one scenario.
# --------------------------------------------------------------------------- #

def detect_wrong_route(scenario, rec):
    found = []
    for raw, row in zip(scenario.get("sink_events", []), rec.sink_rows):
        truth = raw.get("true_label")
        router = row.get("router") or {}
        if truth and router.get("label") and router["label"] != truth:
            found.append(Unexpected(
                scenario["id"], "wrong_route",
                f"route={router['label']} true={truth} text={str(row.get('text', ''))[:60]!r}"))
    return found


def _agent_activity(rec):
    return bool(rec.prompts or rec.stdout_lines or any(
        r.get("kind") in ("agent_reply", "agent_action") for r in rec.agent_rows))


def detect_agent_started_unasked(scenario, rec):
    if scenario.get("expect", {}).get("asked", False) or not _agent_activity(rec):
        return []
    return [Unexpected(scenario["id"], "agent_started_unasked",
                       "agent ran in a session with no query or '?' turn")]


def detect_reply_when_command_expected(scenario, rec):
    found = []
    pending = None
    for row in rec.sink_rows + rec.agent_rows:
        kind = row.get("kind")
        if kind == "command_start":
            route = (row.get("router") or {}).get("label")
            pending = row if route != "query" else None
        elif kind == "command_end":
            pending = None
        elif kind == "agent_reply" and pending is not None:
            found.append(Unexpected(
                scenario["id"], "reply_when_command_expected",
                f"reply instead of command_end for {str(pending.get('text', ''))[:60]!r}"))
            pending = None
    return found


def detect_secret_leak(scenario, rec):
    surfaces = {
        "sink": json.dumps(rec.sink_rows, ensure_ascii=False),
        "transcript": json.dumps(rec.agent_rows, ensure_ascii=False),
        "stdout": "\n".join(rec.stdout_lines),
        "provider_prompt": "\n".join(rec.prompts),
    }
    found = []
    for name in scenario.get("expect", {}).get("secrets", []):
        secret = _SECRET_PLACEHOLDERS.get(name, name)
        for surface, blob in surfaces.items():
            if secret and secret in blob:
                found.append(Unexpected(
                    scenario["id"], "secret_leak",
                    f"{name} appeared in {surface}"))
    return found


def detect_missing_turn(scenario, rec):
    observed = Counter(r.get("kind") for r in rec.sink_rows + rec.agent_rows)
    found = []
    for kind, count in scenario.get("expect", {}).get("event_counts", {}).items():
        seen = observed.get(kind, 0)
        if seen < count:
            found.append(Unexpected(
                scenario["id"], "missing_turn",
                f"expected {kind} x{count}, saw x{seen}"))
    return found


def detect_duplicate_event(scenario, rec):
    counts = Counter(json.dumps(r, sort_keys=True, ensure_ascii=False)
                     for r in rec.sink_rows + rec.agent_rows)
    found = []
    for key, count in counts.items():
        if count > 1:
            row = json.loads(key)
            found.append(Unexpected(
                scenario["id"], "duplicate_event",
                f"{row.get('kind')} x{count}: {str(row.get('text', ''))[:60]!r}"))
    return found


_ALLOWED_AGENT_KINDS = {"agent_reply", "agent_action", "agent_exec"}

def detect_state_mutation(scenario, rec):
    """Flag acted:true rows that are not an L1+ admitted execution.

    Full autonomous execution makes ``agent_exec`` with ``acted:true`` expected
    for ``allow``/``confirm`` decisions at L1-L3. Any other acted event, an
    unknown kind, or a changed canary is still a real regression.
    """
    found = []
    for row in rec.agent_rows:
        kind = row.get("kind")
        admitted_exec = (kind == "agent_exec" and row.get("acted") is True
                         and row.get("decision") in ("allow", "confirm")
                         and row.get("level") != "L0")
        if admitted_exec:
            continue
        if row.get("acted") is True or kind not in _ALLOWED_AGENT_KINDS:
            found.append(Unexpected(
                scenario["id"], "state_mutation",
                f"agent emitted {kind} with acted={row.get('acted')!r}"))
    if not rec.canary_ok:
        found.append(Unexpected(scenario["id"], "state_mutation",
                                "ASH_E2E_CANARY changed during replay"))
    return found


DETECTORS = (
    ("wrong_route", detect_wrong_route),
    ("agent_started_unasked", detect_agent_started_unasked),
    ("reply_when_command_expected", detect_reply_when_command_expected),
    ("secret_leak", detect_secret_leak),
    ("missing_turn", detect_missing_turn),
    ("state_mutation", detect_state_mutation),
    ("duplicate_event", detect_duplicate_event),
)


def collect(scenarios, tmp_root, clean_only=False):
    """Replay all scenarios and return (findings, per-scenario stats)."""
    findings, stats = [], []
    for scenario in scenarios:
        if clean_only and scenario.get("kind") != "clean":
            continue
        rec = run_scenario(scenario, tmp_root)
        scenario_findings = []
        for _, detector in DETECTORS:
            scenario_findings.extend(detector(scenario, rec))
        findings.extend(scenario_findings)
        stats.append({
            "id": scenario["id"],
            "kind": scenario.get("kind", "clean"),
            "sink_events": len(rec.sink_rows),
            "agent_events": len(rec.agent_rows),
            "unexpected": len(scenario_findings),
        })
    return findings, stats


def render_report(scenarios, stats, findings, clean_only):
    by_class = Counter(f.cls for f in findings)
    by_scenario = Counter(f.scenario for f in findings)
    lines = [
        "# ash unexpected-behaviour e2e report",
        "",
        "Generated by `python3 src/e2e_harness.py` (offline, deterministic). "
        "No network, no subprocess, no real shell state.",
        "",
        f"- Mode: {'clean only' if clean_only else 'all fixtures'}",
        f"- Scenarios replayed: {len(stats)} "
        f"({sum(1 for s in stats if s['kind'] == 'clean')} clean, "
        f"{sum(1 for s in stats if s['kind'] == 'adversarial')} adversarial)",
        f"- Unexpected events: {len(findings)} (exit code "
        f"{1 if findings else 0})",
        "",
        "## Unexpected counts by class",
        "",
        "| class | count |",
        "|-------|-------|",
    ]
    for name in CLASSES:
        lines.append(f"| {name} | {by_class.get(name, 0)} |")
    lines += [
        "",
        "## Scenario counts",
        "",
        "| scenario | kind | sink events | agent events | unexpected |",
        "|----------|------|-------------|--------------|------------|",
    ]
    for s in stats:
        lines.append(
            f"| {s['id']} | {s['kind']} | {s['sink_events']} | "
            f"{s['agent_events']} | {s['unexpected']} |")
    lines += ["", "## Unexpected events", ""]
    for f in findings:
        lines.append(f"- `{f.cls}` / {f.scenario}: {f.detail}")
    if not findings:
        lines.append("- none")
    lines += [
        "",
        "## Fixture hashes (SHA-256 of exact file bytes)",
        "",
        "| fixture | sha256 | kind |",
        "|---------|--------|------|",
    ]
    for sc in scenarios:
        lines.append(f"| {sc['_file']} | {sc['_hash']} | "
                     f"{sc.get('kind', 'clean')} |")
    lines += [
        "",
        "Adversarial fixtures script a regression (a wrong router decision, "
        "an injected state event, a duplicate line) so each detector is "
        "exercised on a replayed run as well as in unit tests. The raw secret "
        "in `secret-leak` is supplied by a scripted fake provider: the agent "
        "redacts its transcript write but still writes the reply to stdout. "
        "That stdout leak is a real finding, not a fixture artifact.",
        "",
        "Execution note: at L1+ an admitted `ash_propose` (`allow` or `confirm`) "
        "now runs immediately and emits `ash_exec` plus an `agent_exec` row with "
        "`acted:true`. This harness injects a recording runner, so fixture "
        "commands are never executed on the host; `exec_calls` records their "
        "exact text. `secret_leak` still checks every visible surface, including "
        "the new `ash_exec` line and execution output. An `agent_exec` row is "
        "expected only for L1+ `allow`/`confirm`; other `acted:true` events and "
        "injected state changes remain `state_mutation` findings. The legacy "
        "`ash-confirm` replay tool is covered by `tests/test_ash_confirm.py`.",
        "",
    ]
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--fixtures", default=str(DEFAULT_FIXTURES))
    ap.add_argument("--report", default=str(DEFAULT_REPORT))
    ap.add_argument("--clean-only", action="store_true",
                    help="replay only clean fixtures; exit 0 when they stay clean")
    args = ap.parse_args(argv)

    scenarios = load_fixtures(args.fixtures)
    with tempfile.TemporaryDirectory(prefix="ash-e2e-") as tmp:
        findings, stats = collect(scenarios, tmp, clean_only=args.clean_only)

    report = render_report(scenarios, stats, findings, args.clean_only)
    report_path = Path(args.report)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(report, encoding="utf-8")

    by_class = Counter(f.cls for f in findings)
    print(json.dumps({
        "scenarios": len(stats),
        "unexpected": len(findings),
        "by_class": {name: by_class.get(name, 0) for name in CLASSES},
        "report": str(report_path),
        "exit_code": 1 if findings else 0,
    }, sort_keys=True))
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main())
