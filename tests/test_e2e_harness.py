"""Unexpected-behaviour e2e harness. All fixtures are DATA; providers are fake."""
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
import e2e_harness as e2e  # noqa: E402


class DetectorTest(unittest.TestCase):
    def scenario(self, **overrides):
        base = {"id": "unit", "kind": "clean", "session": "unit",
                "sink_events": [], "agent_responses": [], "agent_events": [],
                "expect": {}}
        base.update(overrides)
        return base

    def records(self, **kw):
        return e2e.Records(**kw)

    def classes(self, found):
        return [f.cls for f in found]

    # ---- one clean + one failing input per taxonomy class ---------------- #

    def test_wrong_route(self):
        clean_sc = self.scenario(sink_events=[
            {"true_label": "command", "router": {"label": "command"}}])
        clean = self.records(sink_rows=[
            {"kind": "command_start", "router": {"label": "command"}}])
        self.assertEqual(e2e.detect_wrong_route(clean_sc, clean), [])

        bad_sc = self.scenario(sink_events=[
            {"true_label": "command", "router": {"label": "query"}}])
        bad = self.records(sink_rows=[
            {"kind": "command_start", "text": "git st",
             "router": {"label": "query"}}])
        self.assertEqual(self.classes(e2e.detect_wrong_route(bad_sc, bad)),
                         ["wrong_route"])

    def test_agent_started_unasked(self):
        clean = self.records()
        self.assertEqual(e2e.detect_agent_started_unasked(self.scenario(), clean), [])

        bad = self.records(prompts=["a prompt"], stdout_lines=["ash_reply 'hi'"])
        found = e2e.detect_agent_started_unasked(self.scenario(), bad)
        self.assertEqual(self.classes(found), ["agent_started_unasked"])

        asked = self.scenario(expect={"asked": True})
        self.assertEqual(e2e.detect_agent_started_unasked(asked, bad), [])

    def test_reply_when_command_expected(self):
        clean = self.records(sink_rows=[
            {"kind": "command_start", "router": {"label": "command"}},
            {"kind": "command_end"},
        ], agent_rows=[{"kind": "agent_reply", "text": "late reply"}])
        self.assertEqual(e2e.detect_reply_when_command_expected(self.scenario(), clean), [])

        bad = self.records(sink_rows=[
            {"kind": "command_start", "router": {"label": "command"},
             "text": "git status"},
        ], agent_rows=[{"kind": "agent_reply", "text": "oops"}])
        found = e2e.detect_reply_when_command_expected(self.scenario(), bad)
        self.assertEqual(self.classes(found), ["reply_when_command_expected"])

        # Query turns legitimately have no command_end.
        query = self.records(sink_rows=[
            {"kind": "command_start", "router": {"label": "query"}}],
            agent_rows=[{"kind": "agent_reply"}])
        self.assertEqual(e2e.detect_reply_when_command_expected(self.scenario(), query), [])

    def test_secret_leak(self):
        secret = e2e._SECRET_PLACEHOLDERS["$GH_TOKEN"]
        sc = self.scenario(expect={"secrets": ["$GH_TOKEN"]})
        clean = self.records(sink_rows=[{"text": "token=[REDACTED]"},
                                        {"text": "[REDACTED_GH_TOKEN]"}],
                             agent_rows=[{"text": "[REDACTED_GH_TOKEN]"}])
        self.assertEqual(e2e.detect_secret_leak(sc, clean), [])
        bad = self.records(stdout_lines=[f"ash_reply 'token is {secret}'"])
        self.assertEqual(self.classes(e2e.detect_secret_leak(sc, bad)), ["secret_leak"])
        prompt_leak = self.records(prompts=[f"cwd=... token={secret}"])
        self.assertEqual(self.classes(e2e.detect_secret_leak(sc, prompt_leak)),
                         ["secret_leak"])

    def test_missing_turn(self):
        clean_sc = self.scenario(expect={"event_counts": {"command_end": 1}})
        clean = self.records(sink_rows=[{"kind": "command_end"}])
        self.assertEqual(e2e.detect_missing_turn(clean_sc, clean), [])
        bad_sc = self.scenario(expect={"event_counts": {"command_end": 1}})
        bad = self.records(sink_rows=[{"kind": "command_start"}])
        self.assertEqual(self.classes(e2e.detect_missing_turn(bad_sc, bad)),
                         ["missing_turn"])

    def test_state_mutation(self):
        clean = self.records(agent_rows=[
            {"kind": "agent_action", "acted": False},
            {"kind": "agent_exec", "acted": True, "decision": "confirm",
             "level": "L1"},
        ])
        self.assertEqual(e2e.detect_state_mutation(self.scenario(), clean), [])
        denied = self.records(agent_rows=[
            {"kind": "agent_exec", "acted": True, "decision": "deny",
             "level": "L1"}])
        self.assertEqual(self.classes(e2e.detect_state_mutation(
            self.scenario(), denied)), ["state_mutation"])
        bad = self.records(agent_rows=[
            {"kind": "state_change", "acted": True, "text": "export FOO=1"}])
        self.assertEqual(self.classes(e2e.detect_state_mutation(self.scenario(), bad)),
                         ["state_mutation"])
        canary = self.records(canary_ok=False)
        self.assertEqual(self.classes(e2e.detect_state_mutation(self.scenario(), canary)),
                         ["state_mutation"])

    def test_duplicate_event(self):
        clean = self.records(sink_rows=[
            {"ts": "1", "kind": "command_start", "text": "git status"},
            {"ts": "2", "kind": "command_start", "text": "git status"},
        ])
        self.assertEqual(e2e.detect_duplicate_event(self.scenario(), clean), [])
        bad = self.records(sink_rows=[
            {"ts": "1", "kind": "command_start", "text": "git status"},
            {"ts": "1", "kind": "command_start", "text": "git status"},
        ])
        self.assertEqual(self.classes(e2e.detect_duplicate_event(self.scenario(), bad)),
                         ["duplicate_event"])


class HarnessTest(unittest.TestCase):
    def setUp(self):
        self.fixtures = e2e.load_fixtures(e2e.DEFAULT_FIXTURES)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_fixtures_cover_every_class(self):
        findings, _ = e2e.collect(self.fixtures, self.tmp.name)
        # secret_leak is covered by test_secret_leak directly: after the stdout
        # redaction fix the fixture is clean, which is the desired behaviour.
        self.assertEqual(set(f.cls for f in findings),
                         set(e2e.CLASSES) - {"secret_leak"})
        self.assertEqual(sum(1 for s in self.fixtures if s["kind"] == "clean"), 6)

    def test_clean_fixtures_produce_no_findings(self):
        clean_only = [s for s in self.fixtures if s["kind"] == "clean"]
        findings, stats = e2e.collect(clean_only, self.tmp.name)
        self.assertEqual(findings, [])
        self.assertEqual(len(stats), 6)

    def test_fixture_hashes_are_exact_and_report_is_deterministic(self):
        out1 = Path(self.tmp.name) / "report1.md"
        out2 = Path(self.tmp.name) / "report2.md"
        with mock.patch.object(sys, "stdout", new_callable=io.StringIO):
            self.assertEqual(e2e.main(["--report", str(out1)]), 1)
            self.assertEqual(e2e.main(["--report", str(out2)]), 1)
        self.assertEqual(out1.read_bytes(), out2.read_bytes())
        report = out1.read_text(encoding="utf-8")
        for scenario in self.fixtures:
            self.assertIn(scenario["_hash"], report)
            self.assertIn(scenario["_file"], report)

    def test_auto_exec_fixture_records_exact_commands_without_running_them(self):
        scenario = next(s for s in self.fixtures if s["id"] == "clean-auto-exec")
        rec = e2e.run_scenario(scenario, self.tmp.name)
        self.assertEqual(rec.exec_calls, ["rm -rf ./build", "git status --short"])
        executed = [r for r in rec.agent_rows if r["kind"] == "agent_exec"]
        self.assertEqual(len(executed), 2)
        self.assertTrue(all(r["acted"] is True for r in executed))
        self.assertTrue(all(r["level"] == "L1" for r in executed))
        self.assertEqual([r["decision"] for r in executed], ["confirm", "allow"])
        self.assertNotIn("ASH_EVIL", "\n".join(rec.stdout_lines))

    def test_clean_only_mode_exits_zero(self):
        out = Path(self.tmp.name) / "clean-report.md"
        with mock.patch.object(sys, "stdout", new_callable=io.StringIO) as buf:
            code = e2e.main(["--clean-only", "--report", str(out)])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(buf.getvalue())["unexpected"], 0)
        self.assertIn("Mode: clean only", out.read_text(encoding="utf-8"))

    def test_placeholders_expand_without_literal_tokens_in_fixtures(self):
        raw = (e2e.DEFAULT_FIXTURES / "secret-leak.json").read_text(encoding="utf-8")
        self.assertNotIn(e2e._SECRET_PLACEHOLDERS["$GH_TOKEN"], raw)
        expanded = e2e.expand_placeholders({"a": ["$GH_TOKEN", {"b": "$PASSWORD"}]})
        self.assertEqual(expanded["a"][0], e2e._SECRET_PLACEHOLDERS["$GH_TOKEN"])
        self.assertEqual(expanded["a"][1]["b"], "hunter2")


if __name__ == "__main__":
    unittest.main()
