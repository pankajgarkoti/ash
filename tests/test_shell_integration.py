import json
import os
import subprocess
import sys
import tempfile
import time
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

    def test_sink_redacts_secrets_in_text_cwd_and_decision(self):
        with tempfile.TemporaryDirectory() as d:
            secret_dir = Path(d) / "deploy ghp_abcdefghijklmnopqrstuvwxyz012345"
            secret_dir.mkdir()
            env = dict(os.environ, ASH_TRANSCRIPT_DIR=d, ASH_SESSION="test3")
            subprocess.run([
                sys.executable, str(ROOT / "src" / "ash_sink.py"),
                "--session", "test3", "--kind", "command_start",
                "--text", "deploy --password hunter2 --token faketoken1234567890123456",
                "--decision", '{"label":"query","text":"--password hunter2"}',
            ], env=env, cwd=secret_dir, check=True, capture_output=True)
            row = json.loads((Path(d) / "test3.jsonl").read_text().strip())
            blob = json.dumps(row)
            for secret in ("hunter2", "faketoken1234567890123456", "ghp_abcdef"):
                self.assertNotIn(secret, blob)
            self.assertIn("password=[REDACTED]", row["text"])
            self.assertIn("password=[REDACTED]", row["router"]["text"])
            self.assertIn("[REDACTED_GH_TOKEN]", row["cwd"])

    def test_client_no_start_is_nonblocking(self):
        with tempfile.TemporaryDirectory() as d:
            env = dict(os.environ, ASH_ROUTER_SOCKET=str(Path(d) / "missing.sock"))
            t0 = time.monotonic()
            p = subprocess.run([
                sys.executable, str(ROOT / "src" / "ash_router_client.py"),
                "--no-start", "echo hi",
            ], env=env, capture_output=True, text=True)
            self.assertLess(time.monotonic() - t0, 1.0)
            self.assertEqual(p.returncode, 0)
            self.assertEqual(p.stdout.strip(), "")

    def test_zsh_uses_stock_hooks_only(self):
        src = (ROOT / "zsh" / "ash.zsh").read_text()
        for forbidden in ("bindkey", "zle -N", "accept-line", "ASH_PENDING_TEXT"):
            self.assertNotIn(forbidden, src)
        self.assertIn('local cmd="$1"', src)
        self.assertIn("--warm", src)
        self.assertIn("--no-start", src)
        self.assertIn("ash-confirm()", src)
        self.assertIn("$ASH_ROOT/src/ash_confirm.py", src)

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
