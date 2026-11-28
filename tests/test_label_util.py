"""Tests for the mechanical mining labeler: wrappers, junk, label rules."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from label_util import (drop_reason, is_junk, label_line,  # noqa: E402
                        strip_wrappers)


class TestLabelUtil(unittest.TestCase):
    def test_strip_bus_frame(self):
        t, sig, _ = strip_wrappers("[event bus] 21:21 agent foo: hello there")
        self.assertIsNone(sig)
        self.assertIn("hello", t)

    def test_strip_markdown(self):
        t, sig, _ = strip_wrappers("## How do I undo this thing today")
        self.assertEqual(t, "How do I undo this thing today")
        t, sig, _ = strip_wrappers("? why is it broken today mate")
        self.assertEqual(sig, "?")

    def test_junk(self):
        self.assertTrue(is_junk('{"a": 1}'))
        self.assertTrue(is_junk("https://example.com/x"))
        self.assertTrue(is_junk(""))
        self.assertTrue(is_junk("x" * 401))
        self.assertFalse(is_junk("how do I undo the last commit"))

    def test_labels(self):
        self.assertEqual(label_line("how do I undo the last commit")[0], "query")
        self.assertEqual(label_line("git st")[0], "command")
        self.assertEqual(label_line("ls -la ~/x | head")[0], "command")
        self.assertEqual(label_line("yo")[0], "mixed")
        self.assertEqual(label_line("परसों सुबह")[0], "out_of_scope")

    def test_guide_faithful_shell_shape_wins(self):
        # LABELING.md rule 1: shell shape wins even inside long prose.
        # The brief orders the same: shell-shaped lines are command.
        lab, via = label_line(
            "Clip ready on the branch today with the poster file attached, "
            "worktree ~/release synced and the docs updated --session 4 now")
        self.assertEqual(lab, "command", via)
        # Real long commands stay command.
        lab, _ = label_line(
            "git log --oneline -10 -- app/ | head -20 && echo done here now")
        self.assertEqual(lab, "command")

    def test_drop_reasons(self):
        self.assertEqual(drop_reason("new comment by u/someone: hi"), "third-party")
        self.assertEqual(drop_reason("finished a turn: blah"), "status-line")
        self.assertIsNone(drop_reason("Rapido login did not stick today"))


if __name__ == "__main__":
    unittest.main()
