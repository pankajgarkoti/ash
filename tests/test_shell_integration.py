import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))


class ShellIntegrationTest(unittest.TestCase):
    def test_sink_writes_redacted_jsonl(self):
        with tempfile.TemporaryDirectory() as d:
            env = dict(os.environ, ASH_TRANSCRIPT_DIR=d, ASH_SESSION="test")
            subprocess.run([
                sys.executable, str(ROOT / "src" / "ash_sink.py"),
                "--session", "test", "--kind", "command_start",
                "--text", "echo ghp_abcdefghijklmnopqrstuvwxyz012345",
                "--decision", '{"label":"query","confidence":0.9,"via":"hybrid+cnn"}',
            ], env=env, check=True, capture_output=True)
            rows = [json.loads(x) for x in (Path(d) / "test.jsonl").read_text().splitlines()]
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["kind"], "command_start")
            self.assertEqual(rows[0]["router"]["label"], "query")
            self.assertIn("[REDACTED_GH_TOKEN]", rows[0]["text"])
            self.assertNotIn("ghp_abcdef", rows[0]["text"])

    def test_command_end_has_exit_code(self):
        with tempfile.TemporaryDirectory() as d:
            env = dict(os.environ, ASH_TRANSCRIPT_DIR=d, ASH_SESSION="test2")
            subprocess.run([
                sys.executable, str(ROOT / "src" / "ash_sink.py"),
                "--session", "test2", "--kind", "command_end",
                "--text", "false", "--exit", "1",
            ], env=env, check=True, capture_output=True)
            row = json.loads((Path(d) / "test2.jsonl").read_text().strip())
            self.assertEqual(row["exit_code"], 1)

    def test_router_one_shot_shape(self):
        out = subprocess.run([
            sys.executable, str(ROOT / "src" / "ash_router.py"),
            "--text", "how do I undo the last commit",
        ], check=True, capture_output=True, text=True).stdout.strip()
        d = json.loads(out)
        self.assertIn(d["label"], ("query", "command"))
        self.assertEqual(d["via"], "hybrid+cnn")
        self.assertIn("hybrid", d)
        self.assertIn("cnn", d)


if __name__ == "__main__":
    unittest.main()
