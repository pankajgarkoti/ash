import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from baseline import Router, evaluate, rule_label, train_router  # noqa: E402


def rec(text, label):
    return {"text": text, "label": label, "source": "synthetic"}


class TestBaseline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tr = [rec("git status", "command"), rec("ls -la /tmp", "command"),
              rec("sudo dnf install -y x", "command"),
              rec("how do I undo the last commit", "query"),
              rec("please clean up merged branches", "query"),
              rec("where did my disk space go", "query")]
        cls.router = train_router(tr)

    def test_sigils(self):
        self.assertEqual(rule_label("? anything here")[0], "query")
        self.assertEqual(rule_label("! git st")[0], "command")

    def test_shell_shape(self):
        self.assertEqual(rule_label("ls -la ~/x | head")[0], "command")
        self.assertEqual(rule_label("export FOO=1")[0], "command")

    def test_router_end_to_end(self):
        out = self.router.route("git status")
        self.assertEqual(out["label"], "command")
        out = self.router.route("how do I undo the last commit")
        self.assertEqual(out["label"], "query")

    def test_evaluate_runs(self):
        ev = [rec("git status", "command"), rec("how do I undo the last commit", "query")]
        rep = evaluate(self.router, ev)
        self.assertEqual(rep["n"], 2)
        self.assertIn("fp_rate", rep)


if __name__ == "__main__":
    unittest.main()
