import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
import ash_shell


class ShellAgentTest(unittest.TestCase):
    def test_explicit_sigil_invokes_even_without_decision(self):
        ok, trigger = ash_shell.should_invoke("? why is git push rejected")
        self.assertTrue(ok)
        self.assertEqual(trigger, "sigil")

    def test_l0_never_invokes(self):
        ok, trigger = ash_shell.should_invoke("? show me", level="L0")
        self.assertFalse(ok)
        self.assertEqual(trigger, "off")

    def test_query_decision_invokes(self):
        d = json.dumps({"label": "query", "confidence": 0.9})
        ok, trigger = ash_shell.should_invoke("find files modified yesterday", d)
        self.assertTrue(ok)
        self.assertEqual(trigger, "nl")

    def test_command_decision_does_not_invoke(self):
        d = json.dumps({"label": "command", "confidence": 0.99})
        ok, _ = ash_shell.should_invoke("git status", d)
        self.assertFalse(ok)

    def test_ask_runs_one_turn_with_fake_provider_and_no_execution(self):
        with tempfile.TemporaryDirectory() as d:
            with patch.dict("os.environ", {"ASH_TRANSCRIPT_DIR": d}):
                stream = io.StringIO()
                outputs = ash_shell.ask(
                    "? explain git st", "shell-test",
                    provider=ash_shell.FakeProvider("reply: use git status"),
                    stream=stream)
                self.assertEqual([o.kind for o in outputs], ["ash_reply"])
                self.assertIn("ash_reply", stream.getvalue())
                rows = [json.loads(x) for x in (Path(d) / "shell-test.jsonl").read_text().splitlines()]
                self.assertTrue(any(r.get("kind") == "agent_query" for r in rows))
                self.assertFalse(any("execute" in r for r in rows))


class ShellTurnsTest(unittest.TestCase):
    """ASH_TURNS pass-through on the shell path used by the zsh fork bridge."""

    class Scripted:
        test_provider = True   # a test double; resolve_provider must keep it

        def __init__(self, *replies):

            self.replies = list(replies)
            self.calls = 0

        def call(self, prompt):
            self.calls += 1
            return self.replies.pop(0) if self.replies else "reply: no more"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = patch.dict("os.environ", {
            "ASH_SESSIONS_DIR": str(Path(self.tmp.name) / "sessions"),
            "ASH_TRANSCRIPT_DIR": str(Path(self.tmp.name) / "sink"),
            # Never touch the real opencode credential store from tests.
            "ASH_OPENCODE_DB": str(Path(self.tmp.name) / "no-such-store.db"),
        })

        self.env.start()
        self.addCleanup(self.env.stop)

    def ask(self, provider, turns=None):
        stream = io.StringIO()
        outputs = ash_shell.ask("? keep working", "shell-turns",
                                decision=json.dumps({"label": "query",
                                                     "confidence": 0.9}),
                                provider=provider, stream=stream, turns=turns)
        return outputs, stream.getvalue()

    def test_env_turns_reach_the_loop_without_a_bridge_change(self):
        with patch.dict("os.environ", {"ASH_TURNS": "2"}):
            provider = self.Scripted("reply: first", "reply: done\ndone")
            _, emitted = self.ask(provider)
        self.assertEqual(provider.calls, 2)
        self.assertEqual(len([line for line in emitted.splitlines()
                              if line.startswith("ash_reply ")]), 1)
        self.assertTrue(any(line.startswith("ash_done ") and "reason=done"
                            in line for line in emitted.splitlines()))
        query = next(r for r in ash_agent_rows("shell-turns")
                     if r.get("kind") == "agent_query")
        self.assertEqual(query["turns"], 2)

    def test_explicit_turns_override_env(self):
        with patch.dict("os.environ", {"ASH_TURNS": "5"}):
            provider = self.Scripted("reply: first", "reply: done\ndone")
            _, emitted = self.ask(provider, turns=2)
        self.assertEqual(provider.calls, 2)
        self.assertTrue(any("reason=done" in line
                            for line in emitted.splitlines()
                            if line.startswith("ash_done ")))

    def test_cli_flag_is_passed_to_ask(self):
        with patch.dict("os.environ", {"ASH_AGENT_ENABLED": "1"}), \
             patch.object(ash_shell, "ask") as ask:
            self.assertEqual(ash_shell.main(["--line", "? x", "--turns", "3"]), 0)
        self.assertEqual(ask.call_args.kwargs["turns"], 3)


def ash_agent_rows(session):
    path = Path(os.environ["ASH_TRANSCRIPT_DIR"]) / f"{session}.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


if __name__ == "__main__":
    unittest.main()
