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
import ash_shell  # noqa: E402
from ash_sink import append as sink_append  # noqa: E402

_FAKE_TOKEN = "ghp_" + "abcdefghijklmnopqrstuvwxyz012345"


class ScriptedProvider:
    """One call per turn; records prompts and the exact call count."""

    test_provider = True   # a test double; resolve_provider must keep it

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
            # Never touch the real opencode credential store from tests.
            "ASH_OPENCODE_DB": str(Path(self.tmp.name) / "no-store.db"),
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
                 runner=None, session=None):
        out = StringIO()
        with mock.patch.object(ash_agent, "OpencodeProvider",
                               side_effect=AssertionError("network used!")):
            outputs = ash_agent.run(session or self.session, provider=provider,
                                    stream=out, level=level, trigger=trigger,
                                    turns=turns,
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
        self.assertNotIn("step one", block)   # question-only: final reply only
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
        with mock.patch.dict(os.environ, {"ASH_DEBUG": "1"}):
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
        self.assertIn("[ash debug] turns=2/2 reason=done proposals=3 "
                      "executed=3 denied=0 duplicates=0", block)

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

    def test_repeated_identical_reply_is_dropped(self):
        same = "I am ash, the assistant in your shell."
        provider = ScriptedProvider("reply: " + same,
                                    "reply: " + same + "\ndone")
        _, emitted = self.run_loop(provider, turns=3)
        replies = [r for r in self.rows if r["kind"] == "agent_reply"]
        self.assertEqual(len(replies), 1)          # one transcript row, not two
        block = self.reply_text(emitted)
        self.assertEqual(block.count(same), 1)     # shown once in the pane
        self.assertEqual(self.done_fields(emitted)["reason"], "done")

    def test_punctuation_and_case_variant_reply_is_dropped(self):
        first = "I am ash, the assistant inside your zsh shell."
        variant = "I AM ASH: the assistant; inside your   zsh shell!"
        provider = ScriptedProvider("reply: " + first,
                                    "reply: " + variant + "\ndone")
        _, emitted = self.run_loop(provider, turns=3)
        replies = [r for r in self.rows if r["kind"] == "agent_reply"]
        self.assertEqual(len(replies), 1)
        self.assertEqual(self.done_fields(emitted)["reason"], "done")

    def test_question_only_invocation_shows_only_the_final_reply(self):
        provider = ScriptedProvider(
            "reply: I am ash, the assistant inside your zsh shell.",
            "reply: I am ash; I run shell commands for you inside zsh.\ndone")
        _, emitted = self.run_loop(provider, turns=4)
        block = self.reply_text(emitted)
        self.assertNotIn("the assistant inside your zsh shell.", block)
        self.assertIn("I run shell commands for you inside zsh.", block)
        self.assertEqual(self.done_fields(emitted)["reason"], "done")
        rows = [r for r in self.rows if r["kind"] == "agent_reply"]
        self.assertEqual(len(rows), 2)   # audit keeps both turns

    def test_typographic_dashes_never_reach_the_pane(self):
        dashed = "I am ash \u2014 the assistant \u2013 inside your zsh."
        provider = ScriptedProvider("reply: " + dashed + "\ndone")
        _, emitted = self.run_loop(provider, turns=2)
        block = self.reply_text(emitted)
        self.assertNotIn("\u2014", block)
        self.assertNotIn("\u2013", block)
        self.assertIn("I am ash, the assistant, inside your zsh.", block)
        row = [r for r in self.rows if r["kind"] == "agent_reply"][0]
        self.assertNotIn("\u2014", row["text"])
        self.assertIn("I am ash, the assistant", row["text"])

    def test_normal_mode_shows_only_the_query_result(self):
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
                                    "reply: the line count is 3\ndone")
        _, emitted = self.run_loop(provider, turns=2, level="L3",
                                   trigger="repair", runner=runner)
        block = self.reply_text(emitted)
        for internal in ("[ash executed]", "[ash done]", "[ash debug]",
                         "exit=", "turns=", "reason=", "writing"):
            self.assertNotIn(internal, block)
        self.assertIn("3 scratch/note.txt", block)
        self.assertTrue(block.rstrip().endswith("the line count is 3"))
        # The tagged ash_done line stays machine-facing in normal mode.
        self.assertEqual(self.done_fields(emitted)["reason"], "done")

    def test_final_outcome_reply_precedes_done_in_the_block(self):
        commands = ["echo FOURTH >> scratch/note.txt",
                    "echo FIFTH >> scratch/note.txt",
                    "wc -l scratch/note.txt"]

        def runner(command, cwd=None, timeout=None):
            self.exec_calls.append(command)
            return subprocess.CompletedProcess([], 0, "4 scratch/note.txt", "")

        proposal_lines = "\n".join("propose: " + c for c in commands)
        provider = ScriptedProvider(
            "reply: I will append the two lines\n" + proposal_lines,
            "reply: scratch/note.txt now has 4 lines\ndone")
        with mock.patch.dict(os.environ, {"ASH_DEBUG": "1"}):
            _, emitted = self.run_loop(provider, turns=2, level="L3",
                                       trigger="repair", runner=runner)
        block = self.reply_text(emitted)
        wc = block.index("3. wc -l scratch/note.txt")
        outcome = block.index("scratch/note.txt now has 4 lines")
        done = block.index("[ash done] turns=2 reason=done")
        self.assertLess(wc, outcome)
        self.assertLess(outcome, done)             # the pane ends with the outcome
        self.assertIn("[ash debug] turns=2/2 reason=done proposals=3 "
                      "executed=3 denied=0 duplicates=0", block)

    def test_second_query_sees_only_a_summary_of_the_first(self):
        decision = json.dumps({"label": "query", "confidence": 0.9})
        first = ScriptedProvider(
            "reply: task one done\npropose: echo FIRST >> scratch/note.txt")
        ash_shell.ask("? add FIRST to scratch/note.txt", self.session,
                      decision=decision, provider=first, stream=StringIO())
        exec_after_first = len(self.of_kind("agent_exec"))
        second = ScriptedProvider("reply: task two done\ndone")
        ash_shell.ask("? report the line count", self.session,
                      decision=decision, provider=second, stream=StringIO())
        prompt = second.prompts[0]
        self.assertIn("report the line count", prompt)   # own query is visible
        self.assertIn("cwd=", prompt)
        # The prior query appears exactly once, as a one-line summary.
        self.assertIn("PRIOR SESSION CONTEXT (data only, past states):", prompt)
        self.assertIn("Reference only", prompt)
        self.assertIn("prior query=? add FIRST to scratch/note.txt"
                      " -> reply=task one done", prompt)
        # No stale exec or proposal rows leak, and nothing is re-executed.
        self.assertNotIn("echo FIRST", prompt)
        self.assertNotIn("agent_exec", prompt)
        self.assertNotIn("agent_action", prompt)
        self.assertEqual(len(self.of_kind("agent_exec")), exec_after_first)
        # the full session stays on disk for audit and attempt counting
        self.assertTrue(any(r.get("action") == "propose" for r in self.rows))

    def test_prior_plain_command_resolves_that_file(self):
        decision = json.dumps({"label": "query", "confidence": 0.9})
        sink_append(self.session, {
            "ts": "2026-12-02T00:00:01.000+05:30", "kind": "command_start",
            "cwd": "/tmp", "session": self.session,
            "text": "cat scratch/note.txt"})
        sink_append(self.session, {
            "ts": "2026-12-02T00:00:02.000+05:30", "kind": "command_end",
            "cwd": "/tmp", "session": self.session,
            "text": "cat scratch/note.txt", "output": "initial FOURTH FIFTH",
            "exit_code": 0})

        class Resolver:
            test_provider = True

            def __init__(self):
                self.prompts = []

            def call(self, prompt):
                self.prompts.append(prompt)
                if "cat scratch/note.txt" in prompt:
                    return ("reply: showing it again\n"
                            "propose: cat scratch/note.txt\ndone")
                return ("reply: Still no file has been named or shown "
                        "in this session")

        provider = Resolver()
        outputs = ash_shell.ask("can you cat that file again", self.session,
                                 decision=decision, provider=provider,
                                 stream=StringIO())
        prompt = provider.prompts[0]
        self.assertIn("PRIOR SESSION CONTEXT (data only, past states):", prompt)
        self.assertIn("Reference only", prompt)
        self.assertIn("prior cmd | text=cat scratch/note.txt", prompt)
        self.assertNotIn("agent_exec", prompt)      # (c) no exec events leak
        proposals = [o for o in outputs if o.kind == "ash_propose"]
        self.assertEqual(len(proposals), 1)          # proposes, does not ask
        self.assertEqual(proposals[0].raw_command, "cat scratch/note.txt")

    def test_prior_context_keeps_only_the_last_three_commands(self):
        decision = json.dumps({"label": "query", "confidence": 0.9})
        for i in range(1, 6):
            sink_append(self.session, {
                "ts": "2026-12-02T00:00:0%d.000+05:30" % i,
                "kind": "command_end", "cwd": "/tmp",
                "session": self.session, "text": "cmd-%d" % i,
                "output": "out-%d" % i, "exit_code": 0})
        provider = ScriptedProvider("reply: done\ndone")
        ash_shell.ask("? what ran", self.session, decision=decision,
                      provider=provider, stream=StringIO())
        prompt = provider.prompts[0]
        self.assertEqual(prompt.count("prior cmd "), 3)
        self.assertNotIn("cmd-1", prompt)
        self.assertNotIn("cmd-2", prompt)
        self.assertIn("cmd-5", prompt)

    def test_prior_context_keeps_only_the_last_three_queries(self):
        decision = json.dumps({"label": "query", "confidence": 0.9})
        prompts = []
        for i in range(1, 6):
            provider = ScriptedProvider("reply: done %d\ndone" % i)
            ash_shell.ask("? question number %d" % i, self.session,
                          decision=decision, provider=provider, stream=StringIO())
            prompts.append(provider.prompts[0])
        prompt = prompts[-1]
        self.assertEqual(prompt.count("prior query="), 3)
        self.assertNotIn("question number 1", prompt)
        self.assertIn("prior query=? question number 4", prompt)

    def test_prior_context_yields_to_the_char_budget(self):
        decision = json.dumps({"label": "query", "confidence": 0.9})
        sink_append(self.session, {
            "ts": "2026-12-02T00:00:01.000+05:30", "kind": "command_end",
            "cwd": "/tmp", "session": self.session,
            "text": "cat scratch/note.txt", "output": "x" * 900,
            "exit_code": 0})
        with mock.patch.dict(os.environ, {"ASH_PROMPT_MAX_CHARS": "400"}):
            provider = ScriptedProvider("reply: done\ndone")
            ash_shell.ask("? what ran", self.session, decision=decision,
                          provider=provider, stream=StringIO())
        prompt = provider.prompts[0]
        self.assertLessEqual(len(prompt), 400)
        self.assertNotIn("PRIOR SESSION CONTEXT", prompt)

    def test_write_task_verifies_live_state_then_appends_missing_lines(self):
        # Tempting prior context: an old cat that saw FOURTH and FIFTH.
        session = "verify-then-write"
        sink_append(session, {
            "ts": "2026-12-02T00:00:01.000+05:30", "kind": "command_end",
            "cwd": "/tmp", "session": session,
            "text": "cat scratch/note.txt", "output": "initial FOURTH FIFTH",
            "exit_code": 0})
        note = ["initial"]                    # the real file: work is missing

        def runner(command, cwd=None, timeout=None):
            self.exec_calls.append(command)
            if command == "cat scratch/note.txt":
                return subprocess.CompletedProcess([], 0, " ".join(note), "")
            if command == "wc -l scratch/note.txt":
                return subprocess.CompletedProcess(
                    [], 0, "%d scratch/note.txt" % len(note), "")
            if command == "echo FOURTH >> scratch/note.txt":
                note.append("FOURTH")
                return subprocess.CompletedProcess([], 0, "", "")
            if command == "echo FIFTH >> scratch/note.txt":
                note.append("FIFTH")
                return subprocess.CompletedProcess([], 0, "", "")
            raise AssertionError(command)

        query = ("add FOURTH using one command, FIFTH using a second, "
                 "report the line count and stop")
        ash_agent.append_audit(session, "agent_query", text=query,
                               trigger="nl", turns=3)
        provider = ScriptedProvider(
            "propose: wc -l scratch/note.txt",           # verify live first
            "propose: echo FOURTH >> scratch/note.txt\n"
            "propose: echo FIFTH >> scratch/note.txt\n"
            "propose: wc -l scratch/note.txt",            # fresh count after
            "reply: the line count is 3\ndone")
        _, emitted = self.run_loop(provider, turns=3, level="L3",
                                   trigger="repair", runner=runner,
                                   session=session)
        prompt = provider.prompts[0]
        self.assertIn("prior cmd | text=cat scratch/note.txt", prompt)
        self.assertIn("output=initial FOURTH FIFTH", prompt)
        self.assertIn("no task may be declared complete from prior", prompt)
        self.assertIn("first verify live state with a read command", prompt)
        # Verification ran before any write; the fresh wc closed the task.
        self.assertEqual(self.exec_calls[0], "wc -l scratch/note.txt")
        self.assertEqual(self.exec_calls,
                         ["wc -l scratch/note.txt",
                          "echo FOURTH >> scratch/note.txt",
                          "echo FIFTH >> scratch/note.txt",
                          "wc -l scratch/note.txt"])
        self.assertEqual(note, ["initial", "FOURTH", "FIFTH"])
        block = self.reply_text(emitted)
        self.assertIn("3 scratch/note.txt", block)
        self.assertNotIn("1 scratch/note.txt", block)   # stale read superseded
        self.assertTrue(block.rstrip().endswith("the line count is 3"))
        self.assertEqual(self.done_fields(emitted)["reason"], "done")

    def test_unresolved_referent_asks_instead_of_inventing(self):
        session = "unresolved-referent"
        ash_agent.append_audit(session, "agent_query",
                               text="can you cat that file again",
                               trigger="nl", turns=2)

        class Asker:
            test_provider = True

            def __init__(self):
                self.prompts = []

            def call(self, prompt):
                self.prompts.append(prompt)
                if "scratch" in prompt or "note.txt" in prompt:
                    # The violating behaviour: invent a marker and claim it.
                    return ("reply: here it is\n"
                            "propose: echo CHECK-LINE\ndone")
                # The compliant behaviour: nothing names a file, so ask.
                return "reply: which file do you mean?\ndone"

        provider = Asker()
        outputs, emitted = self.run_loop(provider, turns=2, level="L1",
                                          trigger="?", session=session)
        prompt = provider.prompts[0]
        self.assertNotIn("PRIOR SESSION CONTEXT", prompt)  # nothing to use
        self.assertEqual([o.kind for o in outputs],
                         ["ash_reply", "agent_action_log"])
        self.assertEqual(self.exec_calls, [])       # zero executed commands
        self.assertNotIn("ash_propose", emitted)
        self.assertNotIn("CHECK-LINE", emitted)     # no invented text anywhere
        block = self.reply_text(emitted)
        self.assertTrue(block.rstrip().endswith("which file do you mean?"))
        self.assertEqual(self.done_fields(emitted)["reason"], "done")
        rows = ash_agent.read_events(session)
        self.assertFalse(any(r.get("kind") == "agent_exec" for r in rows))
        self.assertFalse(any(r.get("action") == "propose" for r in rows))

    def test_within_one_query_all_turns_stay_in_the_window(self):
        decision = json.dumps({"label": "query", "confidence": 0.9})
        provider = ScriptedProvider(
            "reply: adding FOURTH\npropose: echo FOURTH >> scratch/note.txt",
            "reply: done counting\ndone")
        ash_shell.ask("? add FOURTH and report the count", self.session,
                      decision=decision, provider=provider, stream=StringIO(),
                      turns=2)
        self.assertEqual(provider.calls, 2)
        prompt = provider.prompts[1]
        self.assertIn("add FOURTH", prompt)    # same marker frames turn 2
        self.assertIn("echo FOURTH", prompt)   # turn 1's proposal is visible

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

    def test_exact_repeat_across_turns_stops_grounded(self):
        command = "printf SAME >> scratch/note.txt"
        provider = ScriptedProvider("propose: " + command,
                                    "propose: " + command,
                                    "propose: " + command + "\ndone")
        outputs, emitted = self.run_loop(provider, turns=3, level="L3",
                                         trigger="repair")
        # The repeat turn is wasted: the loop stops without a third call.
        self.assertEqual(provider.calls, 2)
        proposals = [o for o in outputs if o.kind == "ash_propose"]
        self.assertEqual([o.attempt for o in proposals], [1, 2])
        self.assertEqual([o.decision for o in proposals], ["allow", "allow"])
        self.assertEqual(self.exec_calls, [command])
        self.assertEqual(len(self.tagged(emitted, "ash_exec")), 1)
        self.assertEqual(self.done_fields(emitted)["reason"], "grounded")
        rows = [r for r in self.of_kind("agent_action")
                if r["action"] == "propose"]
        self.assertEqual(len(rows), 2)
        self.assertTrue(rows[1]["duplicate"])
        self.assertFalse(rows[1]["executed"])
        end = self.of_kind("agent_turn_end")[-1]
        self.assertIs(end["guarded"], True)

    def _note_task_runner(self, command, cwd=None, timeout=None):
        self.exec_calls.append(command)
        if command == "wc -l scratch/note.txt":
            return subprocess.CompletedProcess([], 0, "3", "")
        return subprocess.CompletedProcess([], 0, "", "")

    def test_guarded_stop_grounds_the_result_after_duplicate_reproposals(self):
        writes = ["echo FOURTH >> scratch/note.txt",
                  "echo FIFTH >> scratch/note.txt"]
        session = "grounded-violation"
        provider = ScriptedProvider(
            "reply: I will append the two lines\n"
            + "\n".join("propose: " + c for c in writes)
            + "\npropose: wc -l scratch/note.txt",
            # The violating turn: same writes again plus a hallucinated count.
            "reply: The line count is 5.\n"
            + "\n".join("propose: " + c for c in writes))
        _, emitted = self.run_loop(provider, turns=4, level="L3",
                                   trigger="repair",
                                   runner=self._note_task_runner,
                                   session=session)
        self.assertEqual(provider.calls, 2)          # no third provider call
        self.assertEqual(self.exec_calls,
                         writes + ["wc -l scratch/note.txt"])
        block = self.reply_text(emitted)
        self.assertNotIn("5", block)                # the hallucination is gone
        self.assertTrue(block.rstrip().endswith("3"))
        self.assertEqual(self.done_fields(emitted)["reason"], "grounded")
        stop = [r for r in ash_agent.read_events(session)
                if r["kind"] == "agent_done"][0]
        self.assertEqual(stop["reason"], "grounded")
        with mock.patch.dict(os.environ, {"ASH_DEBUG": "1"}):
            provider = ScriptedProvider(
                "reply: I will append the two lines\n"
                + "\n".join("propose: " + c for c in writes)
                + "\npropose: wc -l scratch/note.txt",
                "reply: The line count is 5.\n"
                + "\n".join("propose: " + c for c in writes))
            self.exec_calls = []
            _, emitted = self.run_loop(provider, turns=4, level="L3",
                                       trigger="repair",
                                       runner=self._note_task_runner,
                                       session="grounded-debug")
        debug_block = self.reply_text(emitted)
        self.assertIn("[ash grounded] 3", debug_block)
        self.assertIn("reason=grounded", emitted)

    def test_complying_report_turn_states_the_captured_value(self):
        writes = ["echo FOURTH >> scratch/note.txt",
                  "echo FIFTH >> scratch/note.txt"]
        provider = ScriptedProvider(
            "reply: I will append the two lines\n"
            + "\n".join("propose: " + c for c in writes)
            + "\npropose: wc -l scratch/note.txt",
            "reply: the line count is 3\ndone")
        _, emitted = self.run_loop(provider, turns=3, level="L3",
                                   trigger="repair",
                                   runner=self._note_task_runner,
                                   session="grounded-comply")
        self.assertEqual(provider.calls, 2)
        self.assertEqual(self.exec_calls,
                         writes + ["wc -l scratch/note.txt"])
        block = self.reply_text(emitted)
        self.assertTrue(block.rstrip().endswith("the line count is 3"))
        self.assertEqual(self.done_fields(emitted)["reason"], "done")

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
