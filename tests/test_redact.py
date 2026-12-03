import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from redact import clean_and_redact, redact  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent


class TestRedact(unittest.TestCase):
    def test_password_assignment(self):
        self.assertIn("[REDACTED]", redact("export TOKEN=abc123xyz456789012345"))

    def test_bearer(self):
        self.assertIn("[REDACTED]", redact("Authorization: Bearer 0000000000000000"))

    def test_space_separated_password(self):
        out = redact("deploy --password 000000 --region us-east-1")
        self.assertNotIn("000000", out)
        self.assertIn("password=[REDACTED]", out)

    def test_space_separated_fake_token(self):
        out = redact("curl -H 'token ghp_0000000000000000000000000000'")
        self.assertNotIn("ghp_000000", out)
        self.assertNotIn("0000000000000000000000000000", out)

    def test_private_key_block(self):
        blob = "-----BEGIN RSA PRIVATE KEY-----\nMIIBEXAMPLEAA==\n-----END RSA PRIVATE KEY-----"
        self.assertEqual(redact(blob), "[REDACTED_PRIVATE_KEY]")

    def test_normal_command_untouched(self):
        cmd = "git log --oneline -10"
        self.assertEqual(redact(cmd), cmd)

    def test_ansi_and_paste_markers_stripped(self):
        self.assertEqual(clean_and_redact("\x1b[200~ls -la\x1b[201~"), "ls -la")


class TestRedactCPaths(unittest.TestCase):
    """Byte-exact checks against the C port, not just the Python source of truth.

    tools/redact_cli.c compiles Src/ash_redact.c with Src/ash_util.c. The long
    real paths below were being redacted by m_blob, so the agent doubted its
    own successful writes. Ordinary paths must survive verbatim; secrets and
    credential-shaped tokens must still be replaced.
    """

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="ash-redact-c.")
        cls.cli = pathlib.Path(cls.tmp.name) / "redact_cli"
        cmd = ["cc", "-I", str(ROOT / "Src"), "-o", str(cls.cli),
               str(ROOT / "tools" / "redact_cli.c"),
               str(ROOT / "Src" / "ash_redact.c"),
               str(ROOT / "Src" / "ash_util.c"), "-lm"]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(f"cannot build redact_cli: {r.stderr}")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def redact(self, raw):
        r = subprocess.run([str(self.cli)], input=raw.encode(),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(r.returncode, 0, r.stderr.decode())
        return r.stdout.decode()

    def test_long_absolute_path_survives_byte_exact(self):
        line = ("wrote /home/pankajgarkoti/Desktop/notes/orchestrator/briefs/"
                "2026-12-03/ashoc.md ok")
        self.assertEqual(self.redact(line), line)

    def test_relative_paths_survive_byte_exact(self):
        line = "src/ash_redact.c tests/test_redact.py ../work/sub/result.txt ./bin/ash-run"
        self.assertEqual(self.redact(line), line)

    def test_long_random_path_segment_is_still_redacted(self):
        self.assertEqual(self.redact("/tmp/abcdefghijklmnopqrstuvwxyz1234/note.md"),
                         "/tmp/[REDACTED]/note.md")

    def test_long_filename_keeps_path_and_extension(self):
        self.assertEqual(self.redact("/tmp/this-is-a-very-long-file-name-with-many-parts.md"),
                         "/tmp/[REDACTED].md")

    def test_github_token_inside_path_is_redacted(self):
        self.assertEqual(self.redact("/tmp/ghp_0000000000000000000000000000/note.md"),
                         "/tmp/[REDACTED_GH_TOKEN]/note.md")

    def test_aws_key_and_bearer_still_redacted(self):
        self.assertEqual(self.redact("AKIA0000000000000000"),
                         "[REDACTED_AWS_KEY]")
        self.assertEqual(self.redact("Authorization: Bearer 0000000000000000"),
                         "Authorization: Bearer [REDACTED]")

    def test_password_assignment_still_redacted(self):
        self.assertEqual(self.redact("deploy --password 000000 --region us-east-1"),
                         "deploy --password=[REDACTED] --region us-east-1")

    def test_plain_blob_and_clean_command_unchanged(self):
        self.assertEqual(self.redact("abcdefghijklmnopqrstuvwxyz"), "[REDACTED]")
        self.assertEqual(self.redact("git log --oneline -10"), "git log --oneline -10")

    def test_ansi_and_paste_markers_stripped_in_c(self):
        self.assertEqual(self.redact("\x1b[200~ls -la\x1b[201~"), "ls -la")


if __name__ == "__main__":
    unittest.main()
