"""Tests for session/source-disjoint splitting."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from schema import split_disjoint  # noqa: E402


def rec(text, label, source="voice", session="s1"):
    return {"text": text, "label": label, "source": source,
            "session": session, "sigil": None}


class TestSplitDisjoint(unittest.TestCase):
    def test_no_session_leak(self):
        recs = [rec(f"line {i} here today", "query", session=f"s{i % 5}")
                for i in range(50)]
        tr, ev = split_disjoint(recs, eval_frac=0.2, seed=7)
        tr_sess = {(r["source"], r["session"]) for r in tr}
        ev_sess = {(r["source"], r["session"]) for r in ev}
        self.assertFalse(tr_sess & ev_sess)
        tr_text = {r["text"] for r in tr}
        self.assertFalse(any(r["text"] in tr_text for r in ev))

    def test_deterministic(self):
        recs = [rec(f"line {i} here today ok", "command", session=f"s{i % 7}")
                for i in range(70)]
        a = split_disjoint(recs, seed=7)
        b = split_disjoint(recs, seed=7)
        self.assertEqual([r["text"] for r in a[0]], [r["text"] for r in b[0]])
        self.assertEqual([r["text"] for r in a[1]], [r["text"] for r in b[1]])

    def test_legacy_no_session_falls_back_to_text(self):
        recs = [{"text": f"cmd {i} here", "label": "command",
                 "source": "synthetic", "sigil": None} for i in range(20)]
        tr, ev = split_disjoint(recs, eval_frac=0.25, seed=7)
        tr_text = {r["text"] for r in tr}
        self.assertFalse(any(r["text"] in tr_text for r in ev))
        self.assertTrue(len(tr) > 0 and len(ev) > 0)


if __name__ == "__main__":
    unittest.main()
