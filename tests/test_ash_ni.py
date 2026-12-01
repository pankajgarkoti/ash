"""Non-interactive shell path: command log, bounded output, shims, gate."""
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
import ash_ni  # noqa: E402
import ash_sink  # noqa: E402

_GH_TOKEN = "ghp_" + "abcdefghijklmnopqrstuvwxyz012345"


class PolicyAndCaptureTest(unittest.TestCase):
    def test_output_is_allowed_only_for_policy_approved_commands(self):
        self.assertTrue(ash_ni.output_allowed("ls -la", "L1"))
        self.assertTrue(ash_ni.output_allowed("git status", "L2"))
        self.assertFalse(ash_ni.output_allowed("rm -rf /tmp/x", "L1"))
        self.assertFalse(ash_ni.output_allowed("git push", "L3"))
        self.assertFalse(ash_ni.output_allowed("ls -la", "L0"))

    def test_bound_caps_before_redaction_and_marks_truncation(self):
        text, truncated = ash_ni.bound("X" * 9000, limit=4000)
        self.assertTrue(truncated)
        self.assertLessEqual(len(text), 4000)
        self.assertIn("[ash: output truncated]", text)
        short, flag = ash_ni.bound("32", limit=4000)
        self.assertEqual(short, "32")
        self.assertFalse(flag)

    def test_capture_redacts_secret_output(self):
        got = ash_ni.capture("printf %s " + _GH_TOKEN, level="L1")
        self.assertTrue(got.included)
        self.assertEqual(got.exit_code, 0)
        self.assertNotIn(_GH_TOKEN, got.text)
        self.assertIn("[REDACTED_GH_TOKEN]", got.text)

    def test_capture_omits_output_for_unconfirmed_sensitive_command(self):
        got = ash_ni.capture("rm -f /tmp/ash-ni-probe-does-not-exist", level="L1")
        self.assertFalse(got.included)
        self.assertEqual(got.text, "")
        self.assertEqual(got.risk, "destructive")
        self.assertEqual(got.decision, "confirm")


class TranscriptTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = mock.patch.dict(os.environ, {
            "ASH_TRANSCRIPT_DIR": self.tmp.name,
            "ASH_SESSIONS_DIR": self.tmp.name,
        })
        self.env.start()
        self.addCleanup(self.env.stop)

    def rows(self, session):
        path = ash_sink.sink_path(session)
        return [json.loads(x) for x in path.read_text().splitlines() if x.strip()]

    def test_run_records_command_and_redacted_output(self):
        stream = io.StringIO()
        code = ash_ni.run("printf %s " + _GH_TOKEN, "ni-run",
                          level="L1", stream=stream)
        self.assertEqual(code, 0)
        self.assertIn("[REDACTED_GH_TOKEN]", stream.getvalue())
        self.assertNotIn(_GH_TOKEN, stream.getvalue())
        rows = self.rows("ni-run")
        self.assertEqual([r["kind"] for r in rows],
                         ["command_start", "command_end"])
        self.assertNotIn(_GH_TOKEN, json.dumps(rows))
        self.assertIn("[REDACTED_GH_TOKEN]", rows[1]["output"])
        self.assertEqual(rows[1]["output_decision"], "allow")

    def test_run_never_attaches_output_for_sensitive_command(self):
        stream = io.StringIO()
        ash_ni.run("rm -f /tmp/ash-ni-probe-does-not-exist", "ni-sensitive",
                   level="L1", stream=stream)
        rows = self.rows("ni-sensitive")
        self.assertNotIn("output", rows[1])
        self.assertEqual(rows[1]["output_omitted"], "unconfirmed-sensitive")
        self.assertEqual(rows[1]["output_risk"], "destructive")
        self.assertEqual(stream.getvalue(), "")

    def test_ni_command_log_is_bounded_and_redacted(self):
        for i in range(350):
            ash_ni.append_ni_command("ni-log", f"echo {_GH_TOKEN} {i}")
        lines = ash_sink.sink_path("ni-log").read_text().splitlines()
        self.assertLessEqual(len(lines), ash_sink.MAX_LOG_LINES)
        blob = "\n".join(lines)
        self.assertNotIn(_GH_TOKEN, blob)
        self.assertIn("[REDACTED_GH_TOKEN]", blob)


class ShimTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = {
            "HOME": os.environ.get("HOME", "/tmp"),
            "PATH": os.environ.get("PATH", ""),
            "ASH_ROOT": str(ROOT),
            "ASH_CONFIG": str(Path(self.tmp.name) / "no-such-config"),
            "ASH_SESSION": "shim-test",
            "ASH_TRANSCRIPT_DIR": self.tmp.name,
            "ASH_SESSIONS_DIR": self.tmp.name,
        }

    def call(self, script, args, extra_env=None):
        env = dict(self.env, **(extra_env or {}))
        return subprocess.run([str(script), *args], env=env,
                              capture_output=True, text=True, timeout=30)

    def test_gate_blocks_shim_when_not_enabled(self):
        p = self.call(ROOT / "bin" / "ash-ask", ["? hi"],
                      {"ASH_AGENT_ENABLED": "0"})
        self.assertEqual(p.returncode, 2)
        self.assertIn("ASH_AGENT_ENABLED=1", p.stderr)

    def test_shim_replies_when_enabled_and_resolves_through_symlink(self):
        link = Path(self.tmp.name) / "ash-ask"
        link.symlink_to(ROOT / "bin" / "ash-ask")
        extra = {"ASH_AGENT_ENABLED": "1",
                 "ASH_FAKE_REPLY": "reply: shim-ok"}
        direct = self.call(ROOT / "bin" / "ash-ask", ["? hi"], extra)
        linked = self.call(link, ["? hi"], extra)
        self.assertEqual(direct.returncode, 0, direct.stderr)
        self.assertEqual(linked.returncode, 0, linked.stderr)
        self.assertIn("ash_reply shim-ok", direct.stdout)
        self.assertEqual(direct.stdout, linked.stdout)

    def test_ash_run_executes_and_records_output(self):
        p = self.call(ROOT / "bin" / "ash-run", ["printf 32"],
                      {"ASH_AGENT_ENABLED": "1"})
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout.strip(), "32")
        rows = [json.loads(x) for x in
                (Path(self.tmp.name) / "shim-test.jsonl").read_text().splitlines()]
        self.assertEqual([r["kind"] for r in rows],
                         ["command_start", "command_end"])
        self.assertEqual(rows[1]["output"], "32")


if __name__ == "__main__":
    unittest.main()
