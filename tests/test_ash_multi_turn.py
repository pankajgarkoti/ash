"""Bounded multi-turn agent loop: self-stop, hard bound, per-turn policy gate.

Fake providers and recording runners only. No host shell and no network.
"""
import json
import os
import shlex
import subprocess
import sys
import tempfile
import unittest
from io import StringIO
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
import ash_agent  # noqa: E402

_FAKE_TOKEN = "ghp_" + "abcdefghijklmnopqrstuvwxyz012345"


class ScriptedProvider:
    """One call per turn; records prompts and the exact call count."""

    def __init__(self, *responses, fallback="reply: no more turns scripted"):
        self.responses = list(responses)
        self.fallback = fallback
        self.prompts = []
        self.calls = 0

    def call(self, prompt):
        self.prompts.append(prompt)
        self.calls += 1
        if self.responses:
            return self.responses.pop(0)
        return self.fallback


class MultiTurnTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = mock.patch.dict(os.environ, {
            "ASH_SESSIONS_DIR": str(Path(self.tmp.name) / "sessions"),
            "ASH_TRANSCRIPT_DIR": str(Path(self.tmp.name) / "sink"),
            "ASH_AGENT_MODEL": "",
            "ASH_AGENT_PROVIDER": "",
            "ASH_OFFLINE": "",
            "ASH_CONTEXT_TURNS": "20",
            "ASH_PROMPT_MAX_CHARS": "12000",
        })
        self.env.start()
        self.addCleanup(self.env.stop)
        self.session = "multi-turn-test"
        self.exec_calls = []
        # No host path to a shell, even if a future change forgets the runner.
        for name in ("run", "Popen", "call", "check_output"):
            patcher = mock.patch.object(ash_agent.subprocess, name,
                                        side_effect=AssertionError("host shell used!"))
            patcher.start()
            self.addCleanup(patcher.stop)

    def recording_runner(self, command, cwd=None, timeout=None):
        self.exec_calls.append(command)
        return subprocess.CompletedProcess([], 0, "runner output", "")

    def run_loop(self, provider, turns=None, level="L1", trigger="?",
                 runner=None):
        out = StringIO()
        with mock.patch.object(ash_agent, "OpencodeProvider",
                               side_effect=AssertionError("network used!")):
            outputs = ash_agent.run(self.session, provider=provider, stream=out,
                                    level=level, trigger=trigger, turns=turns,
                                    runner=runner or self.recording_runner)
        return outputs, out.getvalue()

    def reply_text(self, emitted):
        lines = [line for line in emitted.splitlines()
                 if line.startswith("ash_reply ")]
        self.assertEqual(len(lines), 1)   # one canonical block, not one per turn
        encoded = shlex.split(lines[0])[1]
        return encoded.replace("\\n", "\n").replace("\\\\", "\\")

    @property
    def rows(self):
        return ash_agent.read_events(self.session)

    def sink_rows(self):
        path = Path(os.environ["ASH_TRANSCRIPT_DIR"]) / f"{self.session}.jsonl"
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]

    def of_kind(self, kind):
        return [r for r in self.rows if r.get("kind") == kind]

    def tagged(self, emitted, prefix):
        return [shlex.split(line) for line in emitted.splitlines()
                if line.startswith(prefix + " ")]

    def done_fields(self, emitted):
        lines = self.tagged(emitted, "ash_done")
        self.assertEqual(len(lines), 1)
        return dict(part.split("=", 1) for part in lines[0][1:])

    # ---- self-stop -------------------------------------------------------- #

    def test_stops_on_done(self):
        provider = ScriptedProvider("reply: step one",
                                    "reply: finished\ndone")
        _, emitted = self.run_loop(provider, turns=5)
        self.assertEqual(provider.calls, 2)
        self.assertEqual(self.done_fields(emitted),
                         {"turns": "2", "max_turns": "5", "reason": "done"})
        self.assertEqual(len(self.of_kind("agent_turn_start")), 2)
        self.assertEqual(len(self.of_kind("agent_turn_end")), 2)
        self.assertEqual([r["turn"] for r in self.of_kind("agent_turn_end")],
                         [1, 2])
        self.assertTrue(self.of_kind("agent_turn_end")[-1]["done"])
        stop = self.of_kind("agent_done")
        self.assertEqual(len(stop), 1)
        self.assertEqual((stop[0]["turns"], stop[0]["reason"],
                          stop[0]["max_turns"]), (2, "done", 5))
        block = self.reply_text(emitted)
        self.assertIn("step one", block)
        self.assertIn("finished", block)

    def test_no_extra_provider_call_after_done(self):
        provider = ScriptedProvider("reply: done now\ndone")
        _, emitted = self.run_loop(provider, turns=8)
        self.assertEqual(provider.calls, 1)
        self.assertEqual(self.done_fields(emitted)["turns"], "1")
        self.assertEqual(self.done_fields(emitted)["reason"], "done")
        self.assertEqual(len(self.of_kind("agent_turn_start")), 1)

    def test_stops_at_bound_with_max_turns_reason(self):
        provider = ScriptedProvider("reply: still working",
                                    "reply: still working",
                                    "reply: still working")
        _, emitted = self.run_loop(provider, turns=3)
        self.assertEqual(provider.calls, 3)
        self.assertEqual(self.done_fields(emitted),
                         {"turns": "3", "max_turns": "3", "reason": "max-turns"})
        stop = self.of_kind("agent_done")[0]
        self.assertEqual(stop["reason"], "max-turns")
        self.assertEqual(len([r for r in self.of_kind("agent_turn_start")
                              if r["turn"] == 3]), 1)
        self.assertEqual(len(self.of_kind("agent_exec")), 0)

    # ---- policy on every turn -------------------------------------------- #

    def test_policy_gate_on_a_later_turn(self):
        provider = ScriptedProvider("reply: first I will look around",
                                    "propose: rm -rf ./build\ndone")
        outputs, emitted = self.run_loop(provider, turns=3, level="L1",
                                         trigger="?")
        self.assertEqual(provider.calls, 2)
        proposal = [o for o in outputs if o.kind == "ash_propose"]
        self.assertEqual(len(proposal), 1)
        self.assertEqual(proposal[0].decision, "confirm")
        self.assertEqual(proposal[0].risk, "destructive")
        self.assertTrue(proposal[0].executed)
        self.assertEqual(proposal[0].turn, 2)
        self.assertEqual(self.exec_calls, ["rm -rf ./build"])
        action = [r for r in self.of_kind("agent_action")
                  if r["action"] == "propose"][0]
        self.assertEqual(action["decision"], "confirm")
        self.assertEqual(action["turn"], 2)
        self.assertEqual(self.of_kind("agent_exec")[0]["turn"], 2)
        self.assertEqual(self.done_fields(emitted)["reason"], "done")

    def test_write_task_executed_once_across_turns(self):
        command = "mkdir -p out"
        provider = ScriptedProvider("propose: " + command,
                                    "propose: " + command + "\ndone")
        _, emitted = self.run_loop(provider, turns=2, level="L1", trigger="?")
        self.assertEqual(provider.calls, 2)
        self.assertEqual(self.exec_calls, [command])
        proposals = [r for r in self.of_kind("agent_action")
                     if r["action"] == "propose"]
        self.assertEqual([r["turn"] for r in proposals], [1, 2])
        self.assertEqual([r["executed"] for r in proposals], [True, False])
        self.assertTrue(proposals[1]["duplicate"])
        self.assertEqual(len(self.of_kind("agent_exec")), 1)
        self.assertIn("duplicate: already executed this invocation", emitted)
        self.assertEqual(len(self.tagged(emitted, "ash_exec")), 1)

    def test_display_block_pairs_each_command_with_its_own_result(self):
        commands = [
            ("echo FOURTH >> scratch/note.txt", 0, ""),
            ("echo FIFTH >> scratch/note.txt", 0, ""),
            ("wc -l scratch/note.txt", 0, "3 scratch/note.txt"),
        ]

        def runner(command, cwd=None, timeout=None):
            self.exec_calls.append(command)
            for name, code, output in commands:
                if command == name:
                    return subprocess.CompletedProcess([], code, output, "")
            raise AssertionError("unexpected command: %s" % command)

        proposal_lines = "\n".join("propose: " + c for c, _, _ in commands)
        provider = ScriptedProvider("reply: writing\n" + proposal_lines,
                                    "reply: counted\ndone")
        _, emitted = self.run_loop(provider, turns=2, level="L3",
                                   trigger="repair", runner=runner)
        block = self.reply_text(emitted)
        self.assertEqual(self.exec_calls, [c for c, _, _ in commands])
        self.assertTrue(block.startswith("[ash executed] 3 command(s), in order:"))
        first = block.index("1. echo FOURTH >> scratch/note.txt")
        second = block.index("2. echo FIFTH >> scratch/note.txt")
        third = block.index("3. wc -l scratch/note.txt")
        self.assertLess(first, second)
        self.assertLess(second, third)
        self.assertEqual(block.count("exit=0 (ok)"), 3)
        # The wc output belongs to the third command, not the first header.
        self.assertGreater(block.index("3 scratch/note.txt"), third)
        self.assertNotIn("3 scratch/note.txt", block[first:second])
        self.assertIn("[ash done] turns=2 reason=done", block)

        # The fork bridge drops a second line starting with the exec header.
        # Only the summary header is allowed to use it; all three commands
        # must survive a guard like that.
        kept = []
        seen_header = False
        for line in block.splitlines():
            if line.startswith("[ash executed]"):
                if seen_header:
                    continue
                seen_header = True
            kept.append(line)
        for command, _, _ in commands:
            self.assertIn(command, "\n".join(kept))

    def test_l0_denies_every_turn(self):
        provider = ScriptedProvider("propose: mkdir -p out",
                                    "propose: rm -rf ./build",
                                    "propose: git push origin main")
        outputs, emitted = self.run_loop(provider, turns=3, level="L0",
                                         trigger="?")
        self.assertEqual(provider.calls, 3)
        self.assertEqual([o.decision for o in outputs
                          if o.kind == "ash_propose"], ["deny"] * 3)
        self.assertEqual(self.exec_calls, [])
        self.assertEqual(self.of_kind("agent_exec"), [])
        self.assertEqual(len(self.tagged(emitted, "ash_exec")), 0)
        self.assertEqual(self.done_fields(emitted)["reason"], "max-turns")
        self.assertEqual(len(self.of_kind("agent_done")), 1)

    def test_distinct_proposals_in_later_turns_each_get_attempt_one(self):
        provider = ScriptedProvider("propose: printf FOURTH >> scratch/note.txt",
                                    "propose: printf FIFTH >> scratch/note.txt",
                                    "reply: done\ndone")
        outputs, emitted = self.run_loop(provider, turns=3, level="L3",
                                         trigger="repair")
        proposals = [o for o in outputs if o.kind == "ash_propose"]
        self.assertEqual([o.attempt for o in proposals], [1, 1])
        self.assertEqual([o.decision for o in proposals], ["allow", "allow"])
        self.assertEqual([o.turn for o in proposals], [1, 2])
        self.assertEqual(self.exec_calls, ["printf FOURTH >> scratch/note.txt",
                                           "printf FIFTH >> scratch/note.txt"])
        self.assertEqual(len(self.tagged(emitted, "ash_exec")), 2)
        self.assertEqual(self.done_fields(emitted)["reason"], "done")

    def test_exact_repeat_across_turns_still_hits_the_cap(self):
        command = "printf SAME >> scratch/note.txt"
        provider = ScriptedProvider("propose: " + command,
                                    "propose: " + command,
                                    "propose: " + command + "\ndone")
        outputs, emitted = self.run_loop(provider, turns=3, level="L3",
                                         trigger="repair")
        proposals = [o for o in outputs if o.kind == "ash_propose"]
        self.assertEqual([o.attempt for o in proposals], [1, 2, 3])
        self.assertEqual([o.decision for o in proposals],
                         ["allow", "allow", "deny"])
        self.assertIn("attempt cap of 2 reached", proposals[2].reason)
        # No duplicate execution, and the capped attempt runs nothing.
        self.assertEqual(self.exec_calls, [command])
        self.assertEqual(len(self.tagged(emitted, "ash_exec")), 1)
        rows = [r for r in self.of_kind("agent_action")
                if r["action"] == "propose"]
        self.assertEqual(len(rows), 3)
        self.assertTrue(rows[1]["duplicate"])
        self.assertFalse(rows[1]["executed"])
        self.assertFalse(rows[2]["executed"])

    # ---- bounds, audit and redaction ------------------------------------- #

    def test_turns_resolution_clamps_and_reads_env(self):
        with mock.patch.dict(os.environ, {"ASH_TURNS": "3"}):
            self.assertEqual(ash_agent.resolve_turns(), 3)
            self.assertEqual(ash_agent.resolve_turns("2"), 2)
        with mock.patch.dict(os.environ, {"ASH_TURNS": "999"}):
            self.assertEqual(ash_agent.resolve_turns(), ash_agent.MAX_AGENT_TURNS)
        with mock.patch.dict(os.environ, {"ASH_TURNS": "0"}):
            self.assertEqual(ash_agent.resolve_turns(), 1)
        with mock.patch.dict(os.environ, {"ASH_TURNS": "not-a-number"}):
            with self.assertRaises(ash_agent.AgentError):
                ash_agent.resolve_turns()

    def test_env_selects_multi_turn_and_cli_flag_overrides(self):
        with mock.patch.dict(os.environ, {"ASH_TURNS": "2"}):
            provider = ScriptedProvider("reply: a", "reply: b\ndone")
            _, emitted = self.run_loop(provider)
            self.assertEqual(provider.calls, 2)
            self.assertEqual(self.done_fields(emitted)["reason"], "done")
        with mock.patch.object(ash_agent, "run") as run:
            self.assertEqual(ash_agent.main(["--session", self.session,
                                             "--turns", "4"]), 0)
        self.assertEqual(run.call_args.kwargs["turns"], 4)
        with mock.patch.object(ash_agent, "run",
                               side_effect=ash_agent.AgentError("bad turns")):
            self.assertEqual(ash_agent.main(["--session", self.session]), 2)

    def test_audit_is_in_transcript_and_sink_and_stays_redacted(self):
        provider = ScriptedProvider("reply: secret " + _FAKE_TOKEN + "\ndone")
        _, emitted = self.run_loop(provider, turns=2)
        self.assertNotIn(_FAKE_TOKEN, emitted)
        dumped = json.dumps(self.rows) + json.dumps(self.sink_rows())
        self.assertNotIn(_FAKE_TOKEN, dumped)
        self.assertIn("[REDACTED]", dumped)
        for kind in ("agent_turn_start", "agent_turn_end", "agent_done"):
            self.assertEqual(len(self.of_kind(kind)), 1)
            self.assertTrue(any(r["kind"] == kind for r in self.sink_rows()))

    def test_default_one_turn_has_no_new_events_or_done_line(self):
        provider = ScriptedProvider("reply: plain\ndone")
        _, emitted = self.run_loop(provider)
        self.assertEqual(provider.calls, 1)
        self.assertEqual(self.tagged(emitted, "ash_done"), [])
        self.assertEqual(self.of_kind("agent_turn_start"), [])
        self.assertEqual(self.of_kind("agent_done"), [])


if __name__ == "__main__":
    unittest.main()
