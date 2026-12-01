"""Legacy manual replay path: pure gate, refusals, real harmless execution.

The normal agent path now executes admitted commands itself. Tests here create
pending records with auto-execution patched off so the replay tool can be
checked in isolation. The only real subprocess runs are harmless `echo`s in an
isolated temp directory; every other execution attempt is patched to fail.
"""
import io
import json
import os
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
import ash_agent  # noqa: E402
import ash_confirm  # noqa: E402
from ash_policy import MAX_ATTEMPTS  # noqa: E402

_FAKE_TOKEN = "ghp_" + "abcdefghijklmnopqrstuvwxyz012345"


class FakeProvider:
    def __init__(self, text):
        self.text = text

    def call(self, prompt):
        return self.text


class ConfirmTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = mock.patch.dict(os.environ, {
            "ASH_SESSIONS_DIR": str(Path(self.tmp.name) / "sessions"),
            "ASH_TRANSCRIPT_DIR": str(Path(self.tmp.name) / "legacy"),
            "ASH_AGENT_ENABLED": "",
            "ASH_AGENT_MODEL": "",
            "ASH_AGENT_PROVIDER": "",
            "ASH_OFFLINE": "",
        })
        self.env.start()
        self.addCleanup(self.env.stop)
        self.session = "confirm-session"

    def propose(self, command, level="L1", trigger="?", session=None,
                auto_execute=False):
        """Create one pending proposal; default keeps it for manual replay.

        ``auto_execute=False`` patches the pure execution mapping, not the
        policy gate, so these tests exercise the legacy replay tool without
        consuming the record in the agent turn.
        """
        session = session or self.session
        out = io.StringIO()
        runner = lambda cmd, cwd=None, timeout=None: subprocess.CompletedProcess(
            [], 0, "", "")
        with mock.patch.object(subprocess, "run",
                               side_effect=AssertionError("shell used during propose")):
            with mock.patch.object(ash_agent, "should_execute",
                                   return_value=auto_execute):
                outputs = ash_agent.run(
                    session, provider=FakeProvider("propose: " + command), stream=out,
                    level=level, trigger=trigger, runner=runner)
        line = out.getvalue().splitlines()[0]
        pid = shlex.split(line)[1].split("=", 1)[1]
        return pid, line, outputs[0]

    def rows(self, kind=None, session=None):
        return [r for r in ash_agent.read_events(session or self.session)
                if kind is None or r.get("kind") == kind]

    # ---- id, storage, and the pure gate ---------------------------------- #

    def test_id_is_stable_in_line_transcript_and_pending_store(self):
        pid, line, output = self.propose("echo ash-ok")
        self.assertRegex(pid, r"^p-[0-9a-f]{12}$")
        self.assertIn("id=" + pid, line)
        self.assertEqual(output.proposal_id, pid)
        proposal = [r for r in self.rows("agent_action")
                    if r.get("action") == "propose"][0]
        self.assertEqual(proposal["id"], pid)
        self.assertFalse(proposal["acted"])
        self.assertEqual(proposal["command"], "echo ash-ok")
        self.assertIn(pid, ash_agent.load_pending(self.session))
        self.assertEqual(ash_agent.proposal_id(self.session, 1, "echo ash-ok"), pid)
        self.assertNotEqual(ash_agent.proposal_id("other", 1, "echo ash-ok"), pid)

    def test_valid_record_is_accepted_and_exposes_exact_command(self):
        pid, _, _ = self.propose("echo ash-ok")
        record = ash_agent.load_pending(self.session)[pid]
        check = ash_confirm.check_proposal(self.session, pid)
        self.assertTrue(check.ok, check.reason)
        self.assertEqual(check.command, "echo ash-ok")
        self.assertEqual(check.decision, "allow")
        self.assertEqual(check.attempt, 1)
        self.assertEqual(record["session"], self.session)

    def test_changed_command_is_refused_two_ways(self):
        pid, _, _ = self.propose("echo ash-ok")
        record = ash_agent.load_pending(self.session)[pid]
        mismatch = ash_confirm.check_record(record, self.session, pid,
                                            expected_command="echo something-else")
        self.assertFalse(mismatch.ok)
        self.assertIn("changed-command", mismatch.reason)

        tampered = dict(record, raw_command="rm -rf /tmp/ash")
        ash_agent.write_pending(self.session, pid, tampered)
        check = ash_confirm.check_proposal(self.session, pid)
        self.assertFalse(check.ok)
        self.assertIn("changed-command", check.reason)

    def test_wrong_session_is_refused(self):
        pid, _, _ = self.propose("echo ash-ok")
        record = ash_agent.load_pending(self.session)[pid]
        self.assertIn("wrong-session", ash_confirm.check_record(
            record, "another-session", pid).reason)
        self.assertIn("wrong-session", ash_confirm.check_proposal(
            "another-session", pid).reason)

    def test_spent_cap_is_refused(self):
        pid, _, _ = self.propose("echo ash-ok")
        record = ash_agent.load_pending(self.session)[pid]
        spent_id = ash_agent.proposal_id(self.session, 3, record["command"])
        spent = dict(record, attempt=3)
        check = ash_confirm.check_record(spent, self.session, spent_id)
        self.assertFalse(check.ok)
        self.assertIn("spent-cap", check.reason)
        self.assertIn(str(MAX_ATTEMPTS), check.reason)

    def test_policy_deny_at_execution_time_is_refused(self):
        pid, line, _ = self.propose("echo ash-ok", level="L0")
        self.assertIn("decision=deny", line)
        check = ash_confirm.check_proposal(self.session, pid)
        self.assertFalse(check.ok)
        self.assertIn("policy-deny", check.reason)

    def test_policy_changed_since_proposal_is_refused(self):
        pid, _, _ = self.propose("echo ash-ok")
        record = ash_agent.load_pending(self.session)[pid]
        stale = dict(record, decision="deny")
        check = ash_confirm.check_record(stale, self.session, pid)
        self.assertFalse(check.ok)
        self.assertIn("policy-changed", check.reason)

    def test_unknown_id_is_refused(self):
        check = ash_confirm.check_proposal(self.session, "p-deadbeefdead")
        self.assertFalse(check.ok)
        self.assertIn("unknown-id", check.reason)

    # ---- execution and its transcript row -------------------------------- #

    def test_refusal_runs_nothing_and_logs_acted_false(self):
        pid, _, _ = self.propose("echo ash-ok")
        with mock.patch.object(ash_confirm, "default_runner",
                               side_effect=AssertionError("shell executed")) as runner:
            result = ash_confirm.execute_confirmed(self.session, "p-deadbeefdead")
        self.assertEqual(result.status, "refused")
        runner.assert_not_called()
        self.assertEqual(self.rows("agent_exec"), [])
        refusals = self.rows("agent_confirm")
        self.assertEqual(len(refusals), 1)
        self.assertFalse(refusals[0]["acted"])
        self.assertEqual(refusals[0]["outcome"], "refused")
        proposal = [r for r in self.rows("agent_action")
                    if r.get("action") == "propose"][0]
        self.assertFalse(proposal["acted"])
        self.assertIn(pid, ash_agent.load_pending(self.session))

    def test_integration_confirm_runs_exact_harmless_command(self):
        pid, _, _ = self.propose("echo ASH_CONFIRM_MARKER")
        out = io.StringIO()
        result = ash_confirm.execute_confirmed(self.session, pid, stream=out,
                                               timeout=5)
        self.assertEqual(result.status, "ok", result.reason)
        self.assertEqual(result.exit_code, 0)
        self.assertIn("ASH_CONFIRM_MARKER", result.output)
        self.assertIn("ASH_CONFIRM_MARKER", out.getvalue())
        self.assertIn("outcome=ok", out.getvalue())

        proposed = [r for r in self.rows("agent_action")
                    if r.get("action") == "propose"][0]
        executed = self.rows("agent_exec")
        self.assertEqual(len(executed), 1)
        row = executed[0]
        self.assertEqual(row["command_sha256"], proposed["command_sha256"])
        self.assertTrue(row["acted"])
        self.assertEqual(row["id"], pid)
        self.assertEqual(row["command"], "echo ASH_CONFIRM_MARKER")
        self.assertEqual(row["decision"], "allow")
        self.assertEqual(row["attempt"], 1)
        self.assertEqual(row["outcome"], "ok")
        self.assertEqual(row["exit_code"], 0)
        self.assertIn("ASH_CONFIRM_MARKER", row["output"])
        self.assertNotIn(pid, ash_agent.load_pending(self.session))

    def test_destructive_proposal_waits_for_explicit_confirm(self):
        pid, line, _ = self.propose("rm -rf ./build")
        self.assertIn("decision=confirm", line)
        proposal = [r for r in self.rows("agent_action")
                    if r.get("action") == "propose"][0]
        self.assertFalse(proposal["acted"])
        self.assertEqual(self.rows("agent_exec"), [])

        seen = []
        result = ash_confirm.execute_confirmed(
            self.session, pid,
            runner=lambda command, cwd=None, timeout=None:
                seen.append(command) or subprocess.CompletedProcess([], 0, "", ""))
        self.assertEqual(result.status, "ok")
        self.assertEqual(result.decision, "confirm")
        self.assertEqual(seen, ["rm -rf ./build"])
        row = self.rows("agent_exec")[0]
        self.assertTrue(row["acted"])
        self.assertEqual(row["decision"], "confirm")
        self.assertEqual(row["command"], "rm -rf ./build")

    def test_redaction_fires_but_exact_command_is_what_runs(self):
        pid, line, _ = self.propose("echo " + _FAKE_TOKEN)
        self.assertNotIn(_FAKE_TOKEN, line)
        self.assertIn("[REDACTED_GH_TOKEN]", line)
        seen = {}

        def fake_run(command, cwd=None, timeout=None):
            seen["command"] = command
            return subprocess.CompletedProcess([], 0, "value is " + _FAKE_TOKEN, "")

        result = ash_confirm.execute_confirmed(self.session, pid, runner=fake_run)
        self.assertEqual(result.status, "ok")
        self.assertEqual(seen["command"], "echo " + _FAKE_TOKEN)
        row = self.rows("agent_exec")[0]
        self.assertNotIn(_FAKE_TOKEN, json.dumps(row))
        self.assertIn("[REDACTED_GH_TOKEN]", row["command"])
        self.assertIn("[REDACTED_GH_TOKEN]", row["output"])
        self.assertEqual(shlex.split(ash_confirm.format_ash_confirm(result))[0],
                         "ash_confirm")

    def test_confirmed_id_is_single_use(self):
        pid, _, _ = self.propose("echo ASH_CONFIRM_ONCE")
        with mock.patch.object(ash_confirm, "default_runner",
                               wraps=ash_confirm.default_runner) as runner:
            first = ash_confirm.execute_confirmed(self.session, pid)
            second = ash_confirm.execute_confirmed(self.session, pid)
        self.assertEqual(first.status, "ok")
        self.assertEqual(second.status, "refused")
        self.assertIn("already-executed", second.reason)
        self.assertEqual(runner.call_count, 1)
        self.assertEqual(len(self.rows("agent_exec")), 1)

    def test_auto_executed_proposal_cannot_be_replayed(self):
        seen = []

        def runner(command, cwd=None, timeout=None):
            seen.append(command)
            return subprocess.CompletedProcess([], 0, "", "")

        out = io.StringIO()
        with mock.patch.object(subprocess, "run",
                               side_effect=AssertionError("real shell used")):
            outputs = ash_agent.run(
                self.session, provider=FakeProvider("propose: echo ASH_AUTO"),
                stream=out, level="L1", trigger="?", runner=runner)
        self.assertTrue(outputs[0].executed)
        pid = outputs[0].proposal_id
        self.assertEqual(seen, ["echo ASH_AUTO"])
        self.assertNotIn(pid, ash_agent.load_pending(self.session))

        check = ash_confirm.check_proposal(self.session, pid)
        self.assertFalse(check.ok)
        self.assertIn("already-executed", check.reason)
        with mock.patch.object(ash_confirm, "default_runner",
                               side_effect=AssertionError("replayed!")):
            result = ash_confirm.execute_confirmed(self.session, pid)
        self.assertEqual(result.status, "refused")
        self.assertEqual(len(seen), 1)
        self.assertEqual(len(self.rows("agent_exec")), 1)

    # ---- CLI ------------------------------------------------------------- #

    def _cli(self, pid, session, enabled="1"):
        env = dict(os.environ, ASH_SESSIONS_DIR=str(Path(self.tmp.name) / "sessions"),
                   ASH_TRANSCRIPT_DIR=str(Path(self.tmp.name) / "legacy"),
                   ASH_AGENT_ENABLED=enabled)
        return subprocess.run(
            [sys.executable, str(ROOT / "src" / "ash_confirm.py"), pid,
             "--session", session, "--timeout", "5"],
            env=env, capture_output=True, text=True, timeout=10)

    def test_cli_executes_one_proposal(self):
        pid, _, _ = self.propose("echo ASH_CLI_CONFIRM")
        proc = self._cli(pid, self.session)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("outcome=ok", proc.stdout)
        row = self.rows("agent_exec")[0]
        self.assertIn("ASH_CLI_CONFIRM", row["output"])
        self.assertTrue(row["acted"])

    def test_cli_wrong_session_refuses_without_execution(self):
        pid, _, _ = self.propose("echo ASH_CLI_NOPE")
        proc = self._cli(pid, "other-session")
        self.assertEqual(proc.returncode, 3, proc.stderr)
        self.assertIn("outcome=refused", proc.stdout)
        self.assertIn("wrong-session", proc.stdout)
        self.assertEqual(self.rows("agent_exec"), [])
        self.assertIn(pid, ash_agent.load_pending(self.session))

    def test_cli_requires_opt_in(self):
        pid, _, _ = self.propose("echo ASH_CLI_DISABLED")
        proc = self._cli(pid, self.session, enabled="0")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("ASH_AGENT_ENABLED", proc.stderr)
        self.assertEqual(self.rows("agent_exec"), [])
        self.assertIn(pid, ash_agent.load_pending(self.session))


if __name__ == "__main__":
    unittest.main()
