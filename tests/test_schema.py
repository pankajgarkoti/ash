import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from schema import loads, validate  # noqa: E402


class TestSchema(unittest.TestCase):
    def test_valid(self):
        rec = {"text": "git status", "label": "command", "source": "history"}
        self.assertEqual(validate(rec), [])

    def test_unlabeled_ok(self):
        rec = {"text": "docker yesterday", "label": None, "source": "history"}
        self.assertEqual(validate(rec), [])

    def test_bad_label(self):
        rec = {"text": "x", "label": "shell", "source": "history"}
        self.assertTrue(validate(rec))

    def test_empty_text_rejected(self):
        rec = {"text": "  ", "label": "command", "source": "synthetic"}
        self.assertTrue(validate(rec))

    def test_loads_roundtrip(self):
        import json
        rec = {"text": "how do I undo", "label": "query", "source": "synthetic"}
        self.assertEqual(loads(json.dumps(rec))["label"], "query")


if __name__ == "__main__":
    unittest.main()
