import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from redact import clean_and_redact, redact  # noqa: E402


class TestRedact(unittest.TestCase):
    def test_password_assignment(self):
        self.assertIn("[REDACTED]", redact("export TOKEN=abc123xyz456789012345"))

    def test_bearer(self):
        self.assertIn("[REDACTED]", redact("Authorization: Bearer abcdefgh12345678"))

    def test_private_key_block(self):
        blob = "-----BEGIN RSA PRIVATE KEY-----\nMIIBPAIBAA==\n-----END RSA PRIVATE KEY-----"
        self.assertEqual(redact(blob), "[REDACTED_PRIVATE_KEY]")

    def test_normal_command_untouched(self):
        cmd = "git log --oneline -10"
        self.assertEqual(redact(cmd), cmd)

    def test_ansi_and_paste_markers_stripped(self):
        self.assertEqual(clean_and_redact("\x1b[200~ls -la\x1b[201~"), "ls -la")


if __name__ == "__main__":
    unittest.main()
