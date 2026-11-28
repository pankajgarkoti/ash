import json
import os
import re
import unittest

ROOT = os.path.join(os.path.dirname(__file__), "..")
NON_LATIN = re.compile(r"[\u0400-\u04FF\u0600-\u06FF\u0900-\u097F"
                       r"\u4E00-\u9FFF\uAC00-\uD7AF]")


def load(name):
    with open(os.path.join(ROOT, "data", name), encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


class TestEvalV2(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ev = load("eval-v2.jsonl")
        cls.probe = load("eval-v2-probe.jsonl")
        cls.tr = load("eval-v2-train.jsonl")

    def test_balanced_targets(self):
        q = sum(1 for r in self.ev if r["label"] == "query")
        c = sum(1 for r in self.ev if r["label"] == "command")
        self.assertGreaterEqual(q, 2000, f"query {q}")
        self.assertGreaterEqual(c, 2000, f"command {c}")
        self.assertGreaterEqual(len(self.probe), 2000)

    def test_binary_labels_only(self):
        for r in self.ev + self.probe:
            self.assertIn(r["label"], ("command", "query"), r["text"][:60])

    def test_english_only(self):
        for r in self.ev + self.probe:
            self.assertIsNone(NON_LATIN.search(r["text"]), r["text"][:60])

    def test_disjoint_sessions_and_texts(self):
        ev_keys = {(r.get("source"), r.get("session")) for r in self.ev}
        probe_keys = {(r.get("source"), r.get("session")) for r in self.probe}
        ev_texts = {r["text"] for r in self.ev} | {r["text"] for r in self.probe}
        for r in self.tr:
            self.assertNotIn((r.get("source"), r.get("session")),
                             ev_keys | probe_keys)
            self.assertNotIn(r["text"], ev_texts)

    def test_query_provenance(self):
        from collections import Counter
        srcs = Counter(r.get("source") for r in self.ev
                       if r["label"] == "query")
        # Honest non-squad queries: the pool holds only ~740 (gold + voice +
        # hard, minus gold vetoes), and the stratified 80/20 session split
        # leaves ~70 on the eval side; SQuAD fills to 2000. Threshold guards
        # the shape, not the size.
        nonsquad = sum(n for s, n in srcs.items() if s != "public-squad")
        self.assertGreaterEqual(nonsquad, 50,
                                f"honest non-squad queries too few: {dict(srcs)}")
        self.assertIn("public-squad", srcs)
        # No resurrected mechanical labels: opencode-tool/assistant must not
        # appear as query (gold kept only opencode-user/orch-brief/adversarial).
        for bad in ("opencode-tool", "opencode-assistant", "public-shakespeare"):
            self.assertEqual(srcs.get(bad, 0), 0, bad)

    def test_gold_veto_respected(self):
        gold = load("gold_labels.jsonl")
        veto = {r["text"] for r in gold
                if r["label"] in ("mixed", "excluded", "out_of_scope")}
        gold_q_texts = {r["text"] for r in gold if r["label"] == "query"}
        for r in self.ev:
            # Gold query lines are authoritative (the same string may be
            # mixed/excluded in a different gold session -- context differs).
            # The veto binds non-gold candidates: voice/hard/squad must never
            # resurrect a text gold judged not-query.
            if r["label"] == "query" and r["text"] not in gold_q_texts:
                self.assertNotIn(r["text"], veto)


if __name__ == "__main__":
    unittest.main()
