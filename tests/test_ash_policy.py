"""Pure policy gate tests. No provider, no subprocess, no state mutation."""
import inspect
import shlex
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
import ash_policy  # noqa: E402


class PolicyTest(unittest.TestCase):
    def test_levels_and_triggers_normalize(self):
        self.assertEqual(ash_policy.normalize_level(None), "L1")
        self.assertEqual(ash_policy.normalize_level("l2"), "L2")
        self.assertEqual(ash_policy.normalize_level(0), "L0")
        for level in ash_policy.LEVELS:
            self.assertEqual(ash_policy.normalize_level(level), level)
        with self.assertRaises(ValueError):
            ash_policy.normalize_level("L4")
        self.assertEqual(ash_policy.normalize_trigger("?"), "sigil")
        self.assertEqual(ash_policy.normalize_trigger("not-found"), "fallback")
        self.assertEqual(ash_policy.normalize_trigger("semantic"), "repair")
        self.assertEqual(ash_policy.normalize_trigger(None), "auto")

    def test_all_risk_classes(self):
        cases = {
            "destructive": [
                "rm -rf ./build", "git push --force", "git reset --hard",
                "find . -name '*.log' -delete", "kubectl delete pod p",
                "kill -9 1234", "psql -c 'DROP TABLE users;'",
            ],
            "outward": [
                "git push origin main", "gh pr create --fill",
                "curl -X POST https://example.com/hook", "ssh pi@example.com",
                "scp file user@host:/tmp/", "docker push repo/image",
            ],
            "state-changing": [
                "mkdir -p out", "mv a b", "chmod +x x", "sed -i 's/a/b/' f",
                "export FOO=bar", "cat > notes.txt", "git commit -m x",
                "pip install foo", "systemctl restart sshd",
            ],
            "read-only": [
                "ls -la", "cat notes.txt", "git status --short", "git log --oneline",
                "grep foo bar", "find . -name '*.py'", "pwd", "echo hello",
            ],
        }
        for risk, commands in cases.items():
            for command in commands:
                with self.subTest(command=command, risk=risk):
                    self.assertEqual(ash_policy.classify_risk(command), risk)

    def test_chains_and_substitutions_use_highest_risk(self):
        self.assertEqual(ash_policy.classify_risk("ls -la && rm -rf ./build"),
                         "destructive")
        self.assertEqual(ash_policy.classify_risk("echo $(rm -rf /tmp/x)"),
                         "destructive")
        self.assertEqual(ash_policy.classify_risk('sh -c "rm -rf /tmp/x"'),
                         "destructive")
        self.assertEqual(ash_policy.classify_risk("ls; git push"), "outward")
        self.assertEqual(ash_policy.classify_risk("ls && mkdir out"),
                         "state-changing")

    def test_level_matrix(self):
        cases = [
            ("L0", "?", 1, "git status", "deny"),
            ("L1", "?", 1, "git status", "allow"),
            ("L1", "nl", 1, "mkdir out", "confirm"),
            ("L1", "?", 1, "rm -rf out", "confirm"),
            ("L1", "?", 1, "git push", "confirm"),
            ("L1", "fallback", 1, "git status", "deny"),
            ("L2", "fallback", 1, "git status", "allow"),
            ("L2", "fallback", 1, "mkdir out", "allow"),
            ("L2", "fallback", 1, "rm -rf out", "confirm"),
            ("L2", "repair", 1, "git status", "deny"),
            ("L3", "repair", 1, "git status", "allow"),
            ("L3", "repair", 2, "git status", "allow"),
            ("L3", "repair", 3, "git status", "deny"),
        ]
        for level, trigger, attempt, command, expected in cases:
            with self.subTest(level=level, trigger=trigger, attempt=attempt):
                verdict = ash_policy.decide(command, level, trigger, attempt)
                self.assertEqual(verdict.decision, expected)

    def test_destructive_and_outward_never_allow_under_sigil(self):
        for level in ("L1", "L2", "L3"):
            for command in ("rm -rf out", "git push origin main"):
                with self.subTest(level=level, command=command):
                    verdict = ash_policy.decide(command, level, "?", 1)
                    self.assertEqual(verdict.decision, "confirm")
                    self.assertIn("always requires explicit confirm",
                                  verdict.reason)

    def test_format_is_one_shell_escaped_line(self):
        verdict = ash_policy.decide("rm -rf '/tmp/a b'; echo $(whoami)\nnext",
                                    "L1", "?", 1)
        line = ash_policy.format_ash_propose(verdict)
        self.assertEqual(len(line.splitlines()), 1)
        parts = shlex.split(line)
        self.assertEqual(parts[0], "ash_propose")
        fields = dict(part.split("=", 1) for part in parts[1:])
        self.assertEqual(fields["decision"], "confirm")
        self.assertEqual(fields["attempt"], "1")
        self.assertEqual(fields["command"],
                         "rm -rf '/tmp/a b'; echo $(whoami)\\nnext")

    def test_propose_line_carries_stable_id(self):
        verdict = ash_policy.decide("echo hello", "L1", "?", 1)
        line = ash_policy.format_ash_propose(verdict, proposal_id="p-0123456789ab")
        parts = shlex.split(line)
        self.assertEqual(parts[0], "ash_propose")
        fields = dict(part.split("=", 1) for part in parts[1:])
        self.assertEqual(fields["id"], "p-0123456789ab")
        self.assertEqual(fields["decision"], "allow")
        self.assertNotIn("id=", ash_policy.format_ash_propose(verdict))
        with self.assertRaises(ValueError):
            ash_policy.format_ash_propose(verdict, proposal_id="p-1; rm -rf /")

    def test_module_has_no_execution_primitives(self):
        source = inspect.getsource(ash_policy)
        self.assertNotIn("import subprocess", source)
        self.assertNotIn("subprocess.", source)
        self.assertNotIn("os.system", source)
        self.assertNotIn("Popen", source)
        self.assertNotIn("open(", source)


if __name__ == "__main__":
    unittest.main()
