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


if __name__ == "__main__":
    unittest.main()
