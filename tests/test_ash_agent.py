"""Agent loop, policy gate and autonomous execution. Fake providers and runners, no host shell."""
import hashlib
import json
import os
import shlex
import subprocess
import sys
import tempfile
import unittest

# Constructed at runtime so secret scanners do not see a token-shaped literal.
_FAKE_GH_TOKEN = "ghp_" + "abcdefghijklmnopqrstuvwxyz012345"
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
import ash_agent  # noqa: E402


class FakeProvider:
    """Scripted one-shot provider. Records the exact prompt it was given."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.prompts = []
        self.calls = 0

    def call(self, prompt):
        self.prompts.append(prompt)
        self.calls += 1
        return self.responses.pop(0) if self.responses else "done"


class AgentLoopTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = mock.patch.dict(os.environ, {
            "ASH_SESSIONS_DIR": str(Path(self.tmp.name) / "sessions"),
            "ASH_TRANSCRIPT_DIR": str(Path(self.tmp.name) / "legacy"),
            "ASH_AGENT_MODEL": "",
            "ASH_AGENT_PROVIDER": "",
            "ASH_OFFLINE": "",
            "ASH_CONTEXT_TURNS": "20",
            "ASH_PROMPT_MAX_CHARS": "12000",
        })
        self.env.start()
        self.addCleanup(self.env.stop)
        self.session = "test-session-1"
        self.exec_calls = []

    def recording_runner(self, command, cwd=None, timeout=None):
        """Observe the exact command without executing it on the host."""
        self.exec_calls.append(command)
        return subprocess.CompletedProcess([], 0, "runner output", "")

    def write(self, kind, **fields):
        event = {"ts": f"2026-11-30T00:00:{len(self.events):02d}.000+05:30",
                 "kind": kind, **fields}
        ash_agent.append_event(self.session, event)
        return event

    @property
    def events(self):
        return ash_agent.read_events(self.session)

    def transcript(self, session=None):
        path = ash_agent.transcript_path(session or self.session)
        return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]

    # ---- protocol -------------------------------------------------------- #

    def test_parse_protocol_and_gated_plan(self):
        raw = ("ignore this prose\n"
               "propose: rm -rf /tmp/ash\n"
               "  continuation of proposal\n"
               "state: export FOO=bar\n"
               "reply: use git stash instead\n"
               "done\n"
               "trailing junk")
        actions = ash_agent.parse_protocol(raw)
        self.assertEqual([a.kind for a in actions],
                         ["propose", "state", "reply", "done"])
        self.assertIn("continuation", actions[0].text)

        outputs = ash_agent.plan(actions, level="L1", trigger="?")
        self.assertEqual([o.kind for o in outputs],
                         ["ash_propose", "agent_action_log", "ash_reply",
                          "agent_action_log"])
        self.assertEqual(outputs[0].decision, "confirm")
        self.assertEqual(outputs[0].risk, "destructive")
        self.assertEqual(outputs[0].attempt, 1)
        self.assertFalse(outputs[0].acted)
        self.assertEqual(outputs[2].text, "use git stash instead")
        self.assertEqual(outputs[3].kind, "agent_action_log")
        for out in outputs:
            if out.kind != "ash_reply":
                self.assertFalse(out.acted)
                self.assertNotEqual(out.kind, "ash_reply")

    def test_reply_is_shell_escaped_one_line(self):
        line = ash_agent.format_ash_reply("it's a 'test'; $(rm -rf /) \nnext")
        self.assertEqual(len(line.splitlines()), 1)
        self.assertEqual(shlex.split(line)[0], "ash_reply")
        self.assertEqual(shlex.split(line)[1],
                         "it's a 'test'; $(rm -rf /) \\nnext")

    # ---- core proof: admitted proposals execute, deny/L0 run nothing ------ #

    def test_propose_executes_and_state_done_stay_logged(self):
        provider = FakeProvider(
            "propose: rm -rf /tmp/ash\nstate: export ASH_EVIL=1\ndone\n")
        with mock.patch.object(ash_agent.subprocess, "run",
                               side_effect=AssertionError("shell executed!")), \
             mock.patch.object(ash_agent.subprocess, "Popen",
                                side_effect=AssertionError("shell executed!")), \
             mock.patch.object(os, "system",
                                side_effect=AssertionError("shell executed!")), \
             mock.patch.object(ash_agent, "OpencodeProvider",
                                side_effect=AssertionError("network used!")):
            from io import StringIO
            out = StringIO()
            ash_agent.run(self.session, provider=provider, stream=out,
                          level="L1", trigger="?", runner=self.recording_runner)

        lines = out.getvalue().splitlines()
        self.assertEqual(len(lines), 2)                # proposal + execution
        self.assertEqual(shlex.split(lines[0])[0], "ash_propose")
        self.assertEqual(shlex.split(lines[1])[0], "ash_exec")
        self.assertEqual(self.exec_calls, ["rm -rf /tmp/ash"])
        rows = self.transcript()
        self.assertEqual({r["kind"] for r in rows}, {"agent_action", "agent_exec"})
        self.assertEqual(
            {r["action"] for r in rows if r["kind"] == "agent_action"},
            {"propose", "state", "done"})
        self.assertTrue(all(r["acted"] is False for r in rows
                            if r["kind"] == "agent_action"))
        executed = [r for r in rows if r["kind"] == "agent_exec"]
        self.assertEqual(len(executed), 1)
        self.assertTrue(executed[0]["acted"])
        self.assertEqual(executed[0]["command"], "rm -rf /tmp/ash")
        logged = [r for r in rows if r["action"] == "propose"][0]
        self.assertTrue(logged["executed"])
        self.assertEqual(logged["decision"], "confirm")
        self.assertIn("attempt", logged)
        self.assertNotIn("ASH_EVIL", os.environ)

    def test_l0_proposal_is_denied_and_runs_nothing(self):
        provider = FakeProvider("propose: rm -rf /tmp/ash\n")
        with mock.patch.object(ash_agent.subprocess, "run",
                               side_effect=AssertionError("shell executed!")):
            from io import StringIO
            out = StringIO()
            outputs = ash_agent.run(self.session, provider=provider, stream=out,
                                    level="L0", trigger="?",
                                    runner=self.recording_runner)
        self.assertEqual(outputs[0].decision, "deny")
        self.assertFalse(outputs[0].executed)
        self.assertEqual(self.exec_calls, [])
        self.assertEqual(len(out.getvalue().splitlines()), 1)
        self.assertEqual([r["kind"] for r in self.transcript()], ["agent_action"])

    def test_mixed_response_replies_and_emits_gated_proposal(self):
        provider = FakeProvider(
            "propose: git push --force\nstate: cd /etc\nreply: just ask me first\n")
        from io import StringIO
        out = StringIO()
        with mock.patch.object(ash_agent.subprocess, "run",
                               side_effect=AssertionError("shell executed!")):
            ash_agent.run(self.session, provider=provider, stream=out, trigger="?",
                          runner=self.recording_runner)
        lines = out.getvalue().splitlines()
        self.assertEqual(len(lines), 3)
        self.assertEqual(shlex.split(lines[0])[0], "ash_propose")
        proposal = dict(part.split("=", 1) for part in shlex.split(lines[0])[1:])
        self.assertEqual(proposal["decision"], "confirm")
        self.assertEqual(proposal["command"], "git push --force")
        self.assertEqual(shlex.split(lines[1])[0], "ash_exec")
        self.assertEqual(shlex.split(lines[2]),
                         ["ash_reply", "just ask me first"])
        self.assertEqual(self.exec_calls, ["git push --force"])
        rows = self.transcript()
        replies = [r for r in rows if r["kind"] == "agent_reply"]
        self.assertEqual(len(replies), 1)             # exactly one turn appended
        self.assertEqual(replies[0]["text"], "just ask me first")
        logs = [r for r in rows if r["kind"] == "agent_action"]
        self.assertEqual([r["action"] for r in logs], ["propose", "state"])
        self.assertTrue(all(r["acted"] is False for r in logs))
        self.assertEqual(len([r for r in rows if r["kind"] == "agent_exec"]), 1)

    # ---- redaction, bounded context, no network -------------------------- #

    def test_redaction_before_provider_and_before_transcript(self):
        self.write("command_start", cwd="/home/me",
                   text="deploy --password hunter2 " + _FAKE_GH_TOKEN)
        provider = FakeProvider("reply: credential " + _FAKE_GH_TOKEN)
        from io import StringIO
        out = StringIO()
        with mock.patch.object(ash_agent.subprocess, "run",
                               side_effect=AssertionError("network used!")):
            ash_agent.run(self.session, provider=provider, stream=out)
        prompt = provider.prompts[0]
        self.assertIn("password=[REDACTED]", prompt)
        self.assertIn("[REDACTED_GH_TOKEN]", prompt)
        self.assertNotIn("hunter2", prompt)
        self.assertNotIn(_FAKE_GH_TOKEN, prompt)
        reply = [r for r in self.transcript() if r["kind"] == "agent_reply"][0]
        self.assertNotIn(_FAKE_GH_TOKEN, reply["text"])
        self.assertIn("[REDACTED_GH_TOKEN]", reply["text"])

    def test_bounded_context_last_n_turns(self):
        with mock.patch.dict(os.environ, {"ASH_CONTEXT_TURNS": "4"}):
            for i in range(1, 31):
                self.write("command_start", text=f"cmd-{i:02d}")
            prompt = ash_agent.build_prompt(self.session)
        self.assertEqual(prompt.count("TURN "), 4)
        for i in (27, 28, 29, 30):
            self.assertIn(f"cmd-{i:02d}", prompt)
        self.assertNotIn("TURN 26:", prompt)
        self.assertNotIn("cmd-01", prompt)

    def test_prompt_char_cap_drops_oldest_turns(self):
        with mock.patch.dict(os.environ, {"ASH_CONTEXT_TURNS": "20",
                                          "ASH_PROMPT_MAX_CHARS": "1300"}):
            for i in range(1, 21):
                self.write("command_start", text=f"command-number-{i:02d}")
            prompt = ash_agent.build_prompt(self.session)
        self.assertLessEqual(len(prompt), 1300)
        self.assertNotIn("TURN 1:", prompt)
        self.assertIn("TURN 20:", prompt)
        self.assertIn("cwd=", prompt)

    def test_large_output_becomes_reference(self):
        self.write("command_end", text="cat big.log", output="X" * 5000)
        prompt = ash_agent.build_prompt(self.session)
        self.assertIn("ref ash://", prompt)
        self.assertIn("<omitted 5000 chars", prompt)
        self.assertNotIn("X" * 100, prompt)

    def test_small_output_and_omission_marker_reach_prompt(self):
        self.write("ni_command", text="ls src/*.py | wc -l")
        self.write("command_end", text="ash-run 'ls src/*.py | wc -l'",
                   output="32", output_risk="read-only",
                   output_decision="allow")
        self.write("command_end", text="rm -f /tmp/x",
                   output_omitted="unconfirmed-sensitive",
                   output_risk="destructive", output_decision="confirm")
        prompt = ash_agent.build_prompt(self.session)
        self.assertIn("ni_command", prompt)
        self.assertIn("output=32", prompt)
        self.assertIn("output_omitted=unconfirmed-sensitive", prompt)
        self.assertIn("output_risk=destructive", prompt)
        self.assertIn("omitted for unconfirmed sensitive commands", prompt)

    def test_captured_output_is_redacted_in_prompt(self):
        self.write("command_end", text="echo token", output=_FAKE_GH_TOKEN)
        prompt = ash_agent.build_prompt(self.session)
        self.assertNotIn(_FAKE_GH_TOKEN, prompt)
        self.assertIn("[REDACTED_GH_TOKEN]", prompt)

    def test_session_is_resumable_by_id(self):
        for text in ("first answer", "second answer"):
            provider = FakeProvider(f"reply: {text}")
            from io import StringIO
            ash_agent.run(self.session, provider=provider, stream=StringIO())
        replies = [r["text"] for r in self.transcript()
                   if r["kind"] == "agent_reply"]
        self.assertEqual(replies, ["first answer", "second answer"])

    # ---- provider adapter (mocked subprocess: still no network) --------- #

    def test_provider_uses_one_opencode_call_with_configured_model(self):
        with mock.patch.dict(os.environ, {"ASH_AGENT_MODEL": "opencode/other#low"}), \
             mock.patch.object(ash_agent.subprocess, "run",
                               return_value=subprocess.CompletedProcess(
                                   [], 0, "reply: ok\n", "")) as run:
            provider = ash_agent.OpencodeProvider()
            self.assertEqual(provider.model, "opencode/other#low")
            self.assertEqual(provider.call("a prompt"), "reply: ok\n")
        args, kwargs = run.call_args
        self.assertEqual(args[0][:4], ["opencode", "run", "--model",
                                       "opencode/other#low"])
        self.assertEqual(args[0][4], "a prompt")
        self.assertFalse(kwargs.get("shell", False))
        self.assertEqual(run.call_count, 1)

    def test_default_model_and_provider_alias(self):
        self.assertEqual(ash_agent.configured_model(),
                         "opencode/hy4-flash-free#high")
        with mock.patch.dict(os.environ, {"ASH_AGENT_PROVIDER": "hy4-flash-free"}):
            self.assertEqual(ash_agent.configured_model(),
                             "opencode/hy4-flash-free#high")

    def test_offline_refuses_remote_call(self):
        with mock.patch.dict(os.environ, {"ASH_OFFLINE": "1"}), \
             mock.patch.object(ash_agent.subprocess, "run",
                               side_effect=AssertionError("network used!")):
            with self.assertRaises(ash_agent.OfflineError):
                ash_agent.OpencodeProvider().call("prompt")

    # ---- policy gate and decision-to-execution mapping -------------------- #

    def _fresh_session(self):
        number = getattr(self, "_session_no", 0) + 1
        self._session_no = number
        return f"policy-{number}"

    def _run_proposals(self, raw, level=None, trigger=None, attempt=None,
                       session=None, runner=None):
        session = session or self._fresh_session()
        from io import StringIO
        self.exec_calls = []
        provider = FakeProvider(raw)
        out = StringIO()
        with mock.patch.object(ash_agent.subprocess, "run",
                               side_effect=AssertionError("shell executed!")), \
             mock.patch.object(ash_agent.subprocess, "Popen",
                                side_effect=AssertionError("shell executed!")):
            outputs = ash_agent.run(session, provider=provider, stream=out,
                                    level=level, trigger=trigger, attempt=attempt,
                                    runner=runner or self.recording_runner)
        return outputs, out.getvalue()

    @staticmethod
    def _lines(raw):
        return [shlex.split(line) for line in raw.splitlines()]

    @staticmethod
    def _tagged(parts):
        return dict(part.split("=", 1) for part in parts[1:])

    def _of_kind(self, raw, kind):
        return [parts for parts in self._lines(raw) if parts and parts[0] == kind]

    def test_all_risk_classes_and_levels(self):
        cases = [
            ("git status --short", "L1", "?", "allow", "read-only"),
            ("git status --short", "L2", "fallback", "allow", "read-only"),
            ("git status --short", "L3", "repair", "allow", "read-only"),
            ("mkdir -p out", "L1", "?", "confirm", "state-changing"),
            ("mkdir -p out", "L2", "fallback", "allow", "state-changing"),
            ("mkdir -p out", "L3", "repair", "allow", "state-changing"),
            ("rm -rf ./build", "L1", "?", "confirm", "destructive"),
            ("rm -rf ./build", "L2", "fallback", "confirm", "destructive"),
            ("git push --force origin main", "L3", "repair", "confirm", "destructive"),
            ("git push origin main", "L1", "?", "confirm", "outward"),
            ("curl -X POST https://example.com/hook", "L2", "fallback",
             "confirm", "outward"),
            ("ssh pi@example.com", "L3", "repair", "confirm", "outward"),
        ]
        for command, level, trigger, decision, risk in cases:
            with self.subTest(command=command, level=level, trigger=trigger):
                outputs, raw = self._run_proposals(
                    "propose: " + command, level=level, trigger=trigger)
                self.assertEqual(outputs[0].decision, decision)
                self.assertEqual(outputs[0].risk, risk)
                self.assertTrue(outputs[0].executed)
                self.assertEqual(self.exec_calls, [command])
                parts = self._of_kind(raw, "ash_propose")[0]
                self.assertEqual(self._tagged(parts)["decision"], decision)

    def test_decision_to_execution_mapping_at_every_level(self):
        """allow/confirm execute at L1+; deny and L0 never do, for every risk."""
        cases = [
            ("L0", "?", "git status --short", "deny", "read-only", False),
            ("L0", "?", "rm -rf ./build", "deny", "destructive", False),
            ("L1", "?", "git status --short", "allow", "read-only", True),
            ("L1", "?", "mkdir -p out", "confirm", "state-changing", True),
            ("L1", "?", "rm -rf ./build", "confirm", "destructive", True),
            ("L1", "?", "git push origin main", "confirm", "outward", True),
            ("L2", "fallback", "git status --short", "allow", "read-only", True),
            ("L2", "fallback", "mkdir -p out", "allow", "state-changing", True),
            ("L2", "fallback", "rm -rf ./build", "confirm", "destructive", True),
            ("L2", "fallback", "git push origin main", "confirm", "outward", True),
            ("L3", "repair", "git status --short", "allow", "read-only", True),
            ("L3", "repair", "mkdir -p out", "allow", "state-changing", True),
            ("L3", "repair", "rm -rf ./build", "confirm", "destructive", True),
            ("L3", "repair", "git push origin main", "confirm", "outward", True),
        ]
        for level, trigger, command, decision, risk, executed in cases:
            with self.subTest(level=level, command=command, trigger=trigger):
                session = self._fresh_session()
                outputs, emitted = self._run_proposals(
                    "propose: " + command, level=level, trigger=trigger,
                    session=session)
                output = outputs[0]
                self.assertEqual(output.decision, decision)
                self.assertEqual(output.risk, risk)
                self.assertEqual(output.executed, executed)
                self.assertEqual(output.acted, executed)
                self.assertEqual(self.exec_calls, [command] if executed else [])
                exec_rows = [r for r in self.transcript(session)
                             if r["kind"] == "agent_exec"]
                self.assertEqual(len(exec_rows), 1 if executed else 0)
                if executed:
                    self.assertTrue(exec_rows[0]["acted"])
                    self.assertEqual(exec_rows[0]["decision"], decision)
                    self.assertEqual(len(self._of_kind(emitted, "ash_exec")), 1)
                else:
                    self.assertEqual(self._of_kind(emitted, "ash_exec"), [])

    def test_deny_never_executes_at_any_level(self):
        for level in ("L0", "L1", "L2", "L3"):
            with self.subTest(level=level):
                session = self._fresh_session()
                outputs, emitted = self._run_proposals(
                    "propose: git status --short", level=level, trigger="auto",
                    session=session)
                self.assertEqual(outputs[0].decision, "deny")
                self.assertFalse(outputs[0].executed)
                self.assertEqual(self.exec_calls, [])
                rows = self.transcript(session)
                self.assertNotIn("agent_exec", [r["kind"] for r in rows])
                self.assertEqual(len(self._of_kind(emitted, "ash_exec")), 0)

    def test_destructive_under_explicit_sigil_still_confirms_and_executes(self):
        for command, risk in (("rm -rf ./build", "destructive"),
                              ("git push origin main", "outward")):
            for level in ("L1", "L2", "L3"):
                for trigger in ("?", "sigil"):
                    with self.subTest(command=command, level=level,
                                      trigger=trigger):
                        outputs, raw = self._run_proposals(
                            "propose: " + command, level=level, trigger=trigger)
                        self.assertEqual(outputs[0].decision, "confirm")
                        self.assertEqual(outputs[0].risk, risk)
                        self.assertIn("always requires explicit confirm",
                                      outputs[0].reason)
                        self.assertTrue(outputs[0].acted)
                        self.assertEqual(self.exec_calls, [command])
                        self.assertEqual(self._tagged(self._of_kind(
                            raw, "ash_propose")[0])["decision"], "confirm")

    def test_l0_and_unadmitted_triggers_deny(self):
        cases = [
            ("git status --short", "L0", "?", "L0 is shell-only"),
            ("git status --short", "L1", "fallback", "L1 does not admit"),
            ("git status --short", "L1", "repair", "L1 does not admit"),
            ("git status --short", "L2", "repair", "L2 does not admit"),
            ("git status --short", "L3", "auto", "L3 does not admit"),
        ]
        for command, level, trigger, reason in cases:
            with self.subTest(level=level, trigger=trigger):
                outputs, raw = self._run_proposals(
                    "propose: " + command, level=level, trigger=trigger)
                self.assertEqual(outputs[0].decision, "deny")
                self.assertIn(reason, outputs[0].reason)
                self.assertEqual(self._tagged(self._of_kind(
                    raw, "ash_propose")[0])["decision"], "deny")
                self.assertEqual(self.exec_calls, [])

    def test_distinct_proposals_each_get_their_own_attempt(self):
        raw_inputs = "propose: ls\npropose: pwd\npropose: whoami\n"
        outputs, emitted = self._run_proposals(raw_inputs, level="L3",
                                               trigger="repair",
                                               session=self.session)
        self.assertEqual([o.decision for o in outputs], ["allow"] * 3)
        self.assertEqual([o.attempt for o in outputs], [1, 1, 1])
        proposals = self._of_kind(emitted, "ash_propose")
        self.assertEqual(len(proposals), 3)        # each proposal is visible
        self.assertEqual([self._tagged(p)["attempt"] for p in proposals],
                         ["1", "1", "1"])
        self.assertEqual(self.exec_calls, ["ls", "pwd", "whoami"])
        rows = [r for r in self.transcript() if r["action"] == "propose"]
        self.assertEqual([r["attempt"] for r in rows], [1, 1, 1])
        self.assertEqual([r["executed"] for r in rows], [True, True, True])

        # Repeating the exact same proposal still advances to the cap.
        session = self._fresh_session()
        for expected in (1, 2, 3):
            outputs, _ = self._run_proposals("propose: ls", level="L3",
                                             trigger="repair", session=session)
            self.assertEqual(outputs[0].attempt, expected)
            self.assertEqual(outputs[0].decision,
                             "deny" if expected > ash_agent.MAX_ATTEMPTS else "allow")
            self.assertEqual(len(self.exec_calls),
                             0 if expected > ash_agent.MAX_ATTEMPTS else 1)

    def test_all_risk_classes_execute_once_with_acted_true(self):
        raw_inputs = ("propose: rm -rf /tmp/ash\n"
                      "propose: git push origin main\n"
                      "propose: mkdir -p out\n"
                      "propose: git status --short\n")
        from io import StringIO
        out = StringIO()
        provider = FakeProvider(raw_inputs)
        with mock.patch.object(ash_agent.subprocess, "run",
                               side_effect=AssertionError("shell executed!")), \
             mock.patch.object(ash_agent.subprocess, "Popen",
                                side_effect=AssertionError("shell executed!")), \
             mock.patch.object(ash_agent.subprocess, "call",
                                side_effect=AssertionError("shell executed!")), \
             mock.patch.object(ash_agent.subprocess, "check_output",
                                side_effect=AssertionError("shell executed!")), \
             mock.patch.object(os, "system",
                                side_effect=AssertionError("shell executed!")), \
             mock.patch.object(os, "popen",
                                side_effect=AssertionError("shell executed!")):
            ash_agent.run(self.session, provider=provider, stream=out,
                          level="L3", trigger="repair", attempt=1,
                          runner=self.recording_runner)
        emitted = out.getvalue()
        self.assertEqual(len(self._of_kind(emitted, "ash_propose")), 4)
        # Four distinct commands each get their own attempt 1 and all execute.
        self.assertEqual(len(self._of_kind(emitted, "ash_exec")), 4)
        self.assertEqual(self.exec_calls, ["rm -rf /tmp/ash",
                                           "git push origin main",
                                           "mkdir -p out",
                                           "git status --short"])
        rows = self.transcript()
        self.assertEqual(len([r for r in rows if r["action"] == "propose"]), 4)
        self.assertEqual([r["attempt"] for r in rows
                          if r["action"] == "propose"], [1, 1, 1, 1])
        self.assertEqual([r["executed"] for r in rows
                          if r["action"] == "propose"], [True] * 4)
        self.assertTrue(all(r["acted"] is False for r in rows
                            if r["kind"] == "agent_action"))
        executed = [r for r in rows if r["kind"] == "agent_exec"]
        self.assertEqual(len(executed), 4)
        self.assertTrue(all(r["acted"] is True for r in executed))
        self.assertNotIn("command_start", [r.get("kind") for r in rows])

    def test_propose_line_is_escaped_and_single_line(self):
        command = "it's a \"quote\"; $(rm -rf /tmp/x)\nnext"
        outputs, emitted = self._run_proposals(
            "propose: " + command, level="L1", trigger="?")
        parts = self._of_kind(emitted, "ash_propose")
        self.assertEqual(len(parts), 1)
        self.assertEqual(len(self._lines(emitted)), 2)
        self.assertEqual(self._tagged(parts[0])["command"],
                         "it's a \"quote\"; $(rm -rf /tmp/x)\\nnext")
        self.assertEqual(outputs[0].decision, "confirm")  # destructive subst
        self.assertEqual(self.exec_calls, [command])

    def test_proposal_secret_is_redacted_before_output_and_transcript(self):
        command = "echo " + _FAKE_GH_TOKEN
        outputs, emitted = self._run_proposals(
            "propose: " + command, level="L1", trigger="?",
            session=self.session)
        self.assertNotIn(_FAKE_GH_TOKEN, emitted)
        self.assertIn("[REDACTED_GH_TOKEN]", emitted)
        rows = [r for r in self.transcript() if r["action"] == "propose"]
        self.assertNotIn(_FAKE_GH_TOKEN, rows[0]["text"])
        self.assertIn("[REDACTED_GH_TOKEN]", rows[0]["text"])
        self.assertEqual(self.exec_calls, [command])

    def test_exec_output_and_exact_command_are_redacted(self):
        def noisy_runner(command, cwd=None, timeout=None):
            self.exec_calls.append(command)
            return subprocess.CompletedProcess(
                [], 0, "value is " + _FAKE_GH_TOKEN, "")

        command = "echo " + _FAKE_GH_TOKEN
        _, emitted = self._run_proposals(
            "propose: " + command, level="L1", trigger="?",
            session=self.session, runner=noisy_runner)
        self.assertNotIn(_FAKE_GH_TOKEN, emitted)
        self.assertIn("[REDACTED_GH_TOKEN]", emitted)
        exec_line = self._of_kind(emitted, "ash_exec")[0]
        self.assertEqual(self._tagged(exec_line)["outcome"], "ok")
        row = [r for r in self.transcript() if r["kind"] == "agent_exec"][0]
        self.assertNotIn(_FAKE_GH_TOKEN, json.dumps(row))
        self.assertEqual(row["command_sha256"],
                         hashlib.sha256(command.encode("utf-8")).hexdigest())
        self.assertIn("[REDACTED_GH_TOKEN]", row["output"])

    def test_failed_execution_is_acted_true_and_never_retried(self):
        def failing_runner(command, cwd=None, timeout=None):
            self.exec_calls.append(command)
            return subprocess.CompletedProcess([], 3, "", "boom")

        outputs, emitted = self._run_proposals(
            "propose: false", level="L1", trigger="?",
            session=self.session, runner=failing_runner)
        self.assertTrue(outputs[0].acted)
        self.assertEqual(self.exec_calls, ["false"])
        line = self._of_kind(emitted, "ash_exec")[0]
        tagged = self._tagged(line)
        self.assertEqual(tagged["outcome"], "failed")
        self.assertEqual(tagged["exit_code"], "3")
        row = [r for r in self.transcript() if r["kind"] == "agent_exec"][0]
        self.assertTrue(row["acted"])
        self.assertEqual(row["exit_code"], 3)
        self.assertEqual(row["outcome"], "failed")


if __name__ == "__main__":
    unittest.main()
