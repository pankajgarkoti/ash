"""Tests for the system-docs miner: output validity + origin-disjointness."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from mine_system_docs import (looks_like_command, split_by_origin,  # noqa: E402
                              substitute_placeholders)
from schema import read_jsonl, validate  # noqa: E402

ROOT = os.path.join(os.path.dirname(__file__), "..")
MINED = os.path.join(ROOT, "data", "system_docs.jsonl")


class TestMinerUnits(unittest.TestCase):
    def test_command_shapes(self):
        self.assertTrue(looks_like_command("git status"))
        self.assertTrue(looks_like_command("ls -la ~/x | head"))
        self.assertTrue(looks_like_command("$ sudo dnf install htop"))
        self.assertFalse(looks_like_command("how do I undo the last commit"))
        self.assertFalse(looks_like_command(""))
        self.assertFalse(looks_like_command("x" * 300))

    def test_placeholders_become_concrete(self):
        s = substitute_placeholders("git -C <path> status")
        self.assertNotIn("<", s)
        self.assertNotIn(">", s)

    def test_split_by_origin_disjoint(self):
        recs = [{"text": f"cmd{i}", "session": f"man:{i % 5}"}
                for i in range(200)]
        tr, ev = split_by_origin(recs)
        tr_s = {r["session"] for r in tr}
        ev_s = {r["session"] for r in ev}
        self.assertFalse(tr_s & ev_s)
        self.assertTrue(len(tr) > len(ev) > 0)

    def test_mined_corpus_valid(self):
        self.assertTrue(os.path.isfile(MINED), "run src/mine_system_docs.py")
        recs = read_jsonl(MINED)
        self.assertGreaterEqual(len(recs), 500)
        for r in recs:
            self.assertEqual(validate(r), [], r["text"][:80])
            self.assertEqual(r["label"], "command")
            self.assertEqual(r["source"], "system-docs")
            self.assertTrue(r.get("session"), "origin required for disjointness")
        texts = [r["text"] for r in recs]
        self.assertEqual(len(set(texts)), len(texts), "must be deduped")

    def test_mined_disjoint_from_existing(self):
        mined = {r["text"] for r in read_jsonl(MINED)}
        for p in ("data/agent_commands.jsonl", "data/synthetic_seed.jsonl",
                  "data/hard_cases.jsonl"):
            for r in read_jsonl(os.path.join(ROOT, p)):
                self.assertNotIn(r["text"], mined, f"overlap with {p}")

    def test_mined_no_placeholders_left(self):
        import re
        for r in read_jsonl(MINED):
            self.assertIsNone(re.search(r"<[^<>]{1,30}>", r["text"]),
                              r["text"][:100])


if __name__ == "__main__":
    unittest.main()
