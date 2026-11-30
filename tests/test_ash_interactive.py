"""Opaque interactive sessions: detection, bounded registry, no terminal bytes.

Sink subprocesses use a temp ASH_TRANSCRIPT_DIR; the agent prompt uses a fake
session directory. No network, no real shell state, no terminal capture.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
import ash_agent  # noqa: E402
import ash_interactive as ai  # noqa: E402

SCREEN = "\x1b[2JSCREEN_DUMP_MARKER root@host:~# cat secret.log\x1b[0m"


class InteractiveDetectionTest(unittest.TestCase):
    def test_detect_from_accepted_line(self):
        cases = {
            "vim file.txt": "vim",
            "nvim ~/.zshrc": "nvim",
            "ssh user@host": "ssh",
            "ssh -i key.pem user@host": "ssh",
            "htop": "htop",
            "less big.log": "less",
            "python3": "python3",
            "python3 -i script.py": "python3",
            "sudo -u alice vim /etc/hosts": "vim",
            "FOO=bar env BAZ=1 nvim": "nvim",
            "tmux new -s ash": "tmux",
            "screen -r": "screen",
        }
        for line, expected in cases.items():
            with self.subTest(line=line):
                match = ai.detect_interactive(line)
                self.assertIsNotNone(match, line)
                self.assertEqual(match.name, expected)

    def test_ordinary_and_scripted_lines_are_not_interactive(self):
        for line in ("echo hi", "ls -la", "git status", "python3 script.py",
                     "node -e 'console.log(1)'", "bash -c 'echo hi'",
                     "ssh host uptime", "tmux ls", "git log"):
            with self.subTest(line=line):
                self.assertIsNone(ai.detect_interactive(line))

    def test_detect_from_phase1_event(self):
        match = ai.detect_from_event({"kind": "command_start", "text": "vim x"})
        self.assertEqual(match.name, "vim")
        self.assertEqual(match.kind, "editor")
        self.assertIsNone(ai.detect_from_event(
            {"kind": "interactive_start", "text": "vim x"}))
        self.assertIsNone(ai.detect_from_event({"kind": "command_end", "text": ""}))
        self.assertIsNone(ai.detect_from_event(None))


class InteractiveEventTest(unittest.TestCase):
    def test_start_end_events_carry_no_terminal_bytes(self):
        program = ai.InteractiveProgram("vim", "editor")
        start = ai.start_event(program, "/home/me", "s",
                               "2026-12-01T10:00:00.000+05:30")
        end = ai.end_event(program, "/home/me", "s",
                           "2026-12-01T10:00:05.000+05:30",
                           started="2026-12-01T10:00:00.000+05:30")
        self.assertEqual(start["kind"], "interactive_start")
        self.assertEqual(end["kind"], "interactive_end")
        self.assertEqual(start["program"], "vim")
        self.assertEqual(start["cwd"], "/home/me")
        self.assertEqual(end["duration_ms"], 5000)
        blob = json.dumps([start, end])
        for key in ai.BYTE_FIELDS:
            self.assertNotIn('"' + key + '"', blob)
        self.assertNotIn("SCREEN_DUMP_MARKER", blob)
        self.assertNotIn("\x1b", blob)
        with self.assertRaises(ValueError):
            ai.assert_no_terminal_bytes({"kind": "interactive_start", "text": "x"})

    def test_nested_events_are_marked(self):
        program = ai.InteractiveProgram("nvim", "editor")
        start = ai.start_event(program, "/w", "s", nested=True)
        end = ai.end_event(program, "/w", "s", nested=True)
        self.assertTrue(start["nested"])
        self.assertTrue(end["nested"])


class OpaqueRegistryTest(unittest.TestCase):
    def test_registry_is_bounded_and_lifo(self):
        reg = ai.OpaqueRegistry(max_entries=3)
        for i in range(6):
            reg.begin(f"k{i}", f"prog{i}", "/w", f"t{i}", command_hash=f"h{i}")
        self.assertEqual(len(reg), 3)
        self.assertEqual([e.key for e in reg.entries], ["k3", "k4", "k5"])
        self.assertTrue(reg.is_opaque)
        self.assertEqual(reg.finish("h5").key, "k5")
        self.assertEqual(reg.finish("h4").key, "k4")
        self.assertIsNone(reg.finish("h4"))
        self.assertEqual(reg.finish().key, "k3")
        self.assertFalse(reg.is_opaque)

    def test_registry_persists_without_command_bytes(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "opaque.json"
            reg = ai.OpaqueRegistry()
            reg.begin("k", "vim", "/w", "2026-12-01T10:00:00Z",
                      command_hash="abc", nested=True, program_kind="editor")
            ai.save_registry("s", reg, path=path)
            loaded = ai.load_registry("s", path=path)
            self.assertEqual(loaded.peek().program, "vim")
            self.assertEqual(loaded.peek().program_kind, "editor")
            self.assertTrue(loaded.peek().nested)
            self.assertNotIn("SCREEN_DUMP_MARKER", path.read_text())
            for key in ai.BYTE_FIELDS:
                self.assertNotIn('"' + key + '"', path.read_text())


class SinkInteractiveTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = dict(os.environ, ASH_TRANSCRIPT_DIR=self.tmp.name,
                        ASH_SESSION="s1")

    def sink(self, kind, text):
        subprocess.run([sys.executable, str(ROOT / "src" / "ash_sink.py"),
                        "--session", "s1", "--kind", kind, "--text", text],
                       env=self.env, check=True, capture_output=True)

    def rows(self):
        path = Path(self.tmp.name) / "s1.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()]

    def test_start_end_and_nested_detection(self):
        self.sink("command_start", "bash")
        self.sink("command_start", "vim file.txt")
        self.sink("command_start", "ls -la")
        self.sink("command_end", "ls -la")
        self.sink("command_end", "vim file.txt")
        self.sink("command_end", "bash")
        rows = self.rows()
        self.assertEqual([r["kind"] for r in rows], [
            "interactive_start", "interactive_start", "command_start",
            "command_end", "interactive_end", "interactive_end"])
        self.assertEqual(rows[0]["program"], "bash")
        self.assertNotIn("nested", rows[0])
        self.assertEqual(rows[1]["program"], "vim")
        self.assertTrue(rows[1]["nested"])
        self.assertTrue(rows[2]["nested"])
        self.assertEqual(rows[2]["opaque_program"], "vim")
        self.assertTrue(rows[3]["nested"])
        self.assertTrue(rows[4]["nested"])
        self.assertEqual(rows[4]["program"], "vim")
        self.assertNotIn("nested", rows[5])
        self.assertEqual(rows[5]["program"], "bash")
        sidecar = Path(self.tmp.name) / ".ash-opaque-s1.json"
        self.assertEqual(json.loads(sidecar.read_text())["entries"], [])

    def test_no_terminal_bytes_stored(self):
        line = "vim " + SCREEN
        self.sink("command_start", line)
        self.sink("command_end", line)
        blob = (Path(self.tmp.name) / "s1.jsonl").read_text()
        self.assertNotIn("SCREEN_DUMP_MARKER", blob)
        self.assertNotIn("\x1b", blob)
        self.assertNotIn("root@host", blob)
        for row in self.rows():
            for key in ai.BYTE_FIELDS:
                self.assertNotIn(key, row)

    def test_direct_interactive_kind_ignores_text(self):
        subprocess.run([sys.executable, str(ROOT / "src" / "ash_sink.py"),
                        "--session", "s1", "--kind", "interactive_start",
                        "--text", SCREEN, "--program", "vim"],
                       env=self.env, check=True, capture_output=True)
        row = self.rows()[0]
        self.assertEqual(row["kind"], "interactive_start")
        self.assertEqual(row["program"], "vim")
        self.assertNotIn("SCREEN_DUMP_MARKER", json.dumps(row))


class AgentPromptTest(unittest.TestCase):
    def test_prompt_says_only_start_finish_cwd_and_timestamps(self):
        with tempfile.TemporaryDirectory() as d:
            env = {
                "ASH_SESSIONS_DIR": str(Path(d) / "sessions"),
                "ASH_TRANSCRIPT_DIR": str(Path(d) / "legacy"),
                "ASH_CONTEXT_TURNS": "20",
                "ASH_PROMPT_MAX_CHARS": "12000",
            }
            with mock.patch.dict(os.environ, env):
                session = "prompt-session"
                t0 = "2026-12-01T10:00:00.000+05:30"
                t1 = "2026-12-01T10:00:07.000+05:30"
                program = ai.InteractiveProgram("vim", "editor")
                ash_agent.append_event(
                    session, ai.start_event(program, "/home/me", session, t0))
                ash_agent.append_event(
                    session, ai.end_event(program, "/home/me", session, t1,
                                          started=t0))
                ash_agent.append_event(session, {
                    "ts": "2026-12-01T10:00:08.000+05:30",
                    "kind": "command_start", "text": "ls",
                    "nested": True, "opaque_program": "vim"})
                prompt = ash_agent.build_prompt(session)
                self.assertIn("interactive program started", prompt)
                self.assertIn("interactive program finished", prompt)
                self.assertIn("program=vim", prompt)
                self.assertIn("cwd=/home/me", prompt)
                self.assertIn(t0, prompt)
                self.assertIn(t1, prompt)
                self.assertIn("No screen bytes are captured or shown", prompt)
                self.assertIn("nested_in=vim", prompt)
                self.assertNotIn("SCREEN_DUMP_MARKER", prompt)
                self.assertNotIn("\x1b", prompt)

    def test_byte_bearing_interactive_event_is_rejected(self):
        with self.assertRaises(ValueError):
            ai.prompt_line({"kind": "interactive_start", "text": SCREEN}, 1)


if __name__ == "__main__":
    unittest.main()
