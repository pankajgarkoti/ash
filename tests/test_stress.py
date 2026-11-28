"""Tests for the stress harness: counting, sizing, determinism, no-execution."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

SRC = os.path.join(os.path.dirname(__file__), "..", "src")
sys.path.insert(0, SRC)
from baseline import train_router  # noqa: E402
from stress import metrics, score  # noqa: E402

ROOT = os.path.join(os.path.dirname(__file__), "..")


def tiny_router():
    def rec(text, label):
        return {"text": text, "label": label, "source": "synthetic"}
    tr = [rec("git status", "command"), rec("ls -la /tmp", "command"),
          rec("how do I undo the last commit", "query"),
          rec("please clean up merged branches", "query")]
    return train_router(tr)


class TestStressMetrics(unittest.TestCase):
    def test_fp_fn_counting(self):
        rows = [
            {"text": "a", "label": "command", "pred": "query",
             "conf": 0.9, "via": "nb", "source": "s", "session": "x"},
            {"text": "b", "label": "command", "pred": "command",
             "conf": 0.9, "via": "nb", "source": "s", "session": "x"},
            {"text": "c", "label": "query", "pred": "command",
             "conf": 0.9, "via": "nb", "source": "s", "session": "x"},
            {"text": "d", "label": "query", "pred": "query",
             "conf": 0.9, "via": "nb", "source": "s", "session": "x"},
            {"text": "e", "label": "mixed", "pred": "command",
             "conf": 0.9, "via": "nb", "source": "s", "session": "x"},
        ]
        m = metrics(rows)
        self.assertEqual(m["n_scored"], 4)
        self.assertEqual(m["fp"], 1)
        self.assertEqual(m["fn"], 1)
        self.assertEqual(m["fp_rate"], 0.5)
        self.assertEqual(m["fn_rate"], 0.5)
        self.assertEqual(m["n_mixed"], 1)
        self.assertEqual(m["mixed_to_query"], 0)
        # Calibration buckets partition the scored set.
        self.assertEqual(sum(b["n"] for b in m["calibration"]), 4)
        # Top lists bounded.
        self.assertLessEqual(len(m["top_fp"]), 20)
        self.assertLessEqual(len(m["top_fn"]), 20)

    def test_score_routes_without_executing(self):
        router = tiny_router()
        rows = score(router, [{"text": "git status", "label": "command",
                               "source": "t", "session": "s"}])
        self.assertEqual(rows[0]["pred"], "command")
        self.assertIn("conf", rows[0])

    def test_simulated_sizing(self):
        # hours*rate defines the simulated line count, not wall-clock time.
        out = os.path.join(tempfile.mkdtemp(), "rep.md")
        mod = os.path.join(tempfile.mkdtemp(), "m.json")
        p = subprocess.run(
            [sys.executable, os.path.join(SRC, "stress.py"),
             "--hours", "2", "--rate", "100", "--seed", "7",
             "--report", out, "--model-out", mod],
            capture_output=True, text=True, cwd=ROOT, timeout=120)
        self.assertEqual(p.returncode, 0, p.stderr[-2000:])
        rep = json.loads(p.stdout.split("report ->")[0])
        self.assertEqual(rep["sim_lines"], 200)
        self.assertTrue(os.path.isfile(out))
        with open(out) as f:
            self.assertIn("Top false positives", f.read())

    def test_deterministic_stream(self):
        def run():
            p = subprocess.run(
                [sys.executable, os.path.join(SRC, "stress.py"),
                 "--hours", "1", "--rate", "300", "--seed", "42",
                 "--report", os.path.join(tempfile.mkdtemp(), "r.md"),
                 "--model-out", os.path.join(tempfile.mkdtemp(), "m.json")],
                capture_output=True, text=True, cwd=ROOT, timeout=120)
            self.assertEqual(p.returncode, 0, p.stderr[-2000:])
            return json.loads(p.stdout.split("report ->")[0])
        a, b = run(), run()
        self.assertEqual(a["accuracy"], b["accuracy"])
        self.assertEqual(a["fp"], b["fp"])
        self.assertEqual(a["fn"], b["fn"])

    def test_no_execution_primitives(self):
        import re
        with open(os.path.join(SRC, "stress.py")) as f:
            src = f.read()
        # Usage patterns (not prose): no imports/calls that could execute.
        # \b keeps load_eval() from matching eval(.
        for prim in (r"import\s+subprocess", r"\bos\.system\s*\(",
                     r"\bpopen\s*\(", r"\bos\.exec", r"\bos\.spawn",
                     r"\beval\s*\(", r"__import__", r"\bimport\s+socket\b",
                     r"\bimport\s+urllib", r"\bimport\s+requests\b",
                     r"\bimport\s+openai\b"):
            self.assertIsNone(re.search(prim, src),
                              f"stress.py must not contain {prim}")

    def test_hard_cases_validate(self):
        sys.path.insert(0, SRC)
        from schema import read_jsonl
        recs = read_jsonl(os.path.join(ROOT, "data", "hard_cases.jsonl"))
        self.assertGreaterEqual(len(recs), 100)
        for r in recs:
            self.assertEqual(r["source"], "adversarial")

    def test_voice_queries_validate(self):
        sys.path.insert(0, SRC)
        from schema import read_jsonl
        recs = read_jsonl(os.path.join(ROOT, "data", "voice_queries.jsonl"))
        self.assertGreaterEqual(len(recs), 5000)
        # Router is ENGLISH-ONLY: non-English lines are out_of_scope and
        # excluded from training/eval metrics; the English slice is query.
        self.assertTrue(all(r["label"] in ("query", "out_of_scope")
                            for r in recs))
        en = [r for r in recs if r["label"] == "query"]
        self.assertGreaterEqual(len(en), 500)


if __name__ == "__main__":
    unittest.main()
