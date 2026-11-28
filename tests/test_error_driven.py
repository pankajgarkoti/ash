import os
import re
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from error_driven import (  # noqa: E402
    command_found,
    error_driven_route,
    first_token,
    is_destructive,
    is_excluded,
    run_comparison,
    static_parse_ok,
    zsh_syntax_ok,
)

ROOT = os.path.join(os.path.dirname(__file__), "..")


class TestErrorDriven(unittest.TestCase):
    def test_parse_errors_fall_back(self):
        for bad in ("echo 'unclosed", 'echo "unclosed', "ls |",
                    "git commit &&", "echo $(unclosed"):
            out = error_driven_route(bad, use_zsh=False)
            self.assertEqual(out["label"], "query", bad)
            self.assertTrue(out["would_run"])

    def test_agrees_with_zsh(self):
        # Static checker must never contradict `zsh -n` on these probes:
        # it may only be *less* sensitive (ok where zsh fails is allowed,
        # fail where zsh passes is a bug).
        probes = ["git status", "ls -la ~/x | head", "echo 'hi'",
                  "grep foo bar", "docker yesterday",
                  "find . -name x", "echo 'unclosed", "ls |"]
        for p in probes:
            z_ok, _ = zsh_syntax_ok(p)
            s_ok, _ = static_parse_ok(p)
            if z_ok:
                self.assertTrue(s_ok, p)

    def test_not_found_falls_back(self):
        out = error_driven_route("blargle the wargle", use_zsh=False)
        self.assertEqual(out["label"], "query")
        self.assertIn("127", out["trigger"])

    def test_known_commands_stay_shell(self):
        for cmd in ("git status", "ls -la /tmp", "docker ps",
                    "find . -name foo", "grep pattern file"):
            out = error_driven_route(cmd, use_zsh=False)
            self.assertEqual(out["label"], "command", cmd)

    def test_exclusions_never_trigger(self):
        # Normal non-zero exits stay shell even though they "fail".
        for cmd in ("grep needle haystack", "diff a b", "test -f /x",
                    "systemctl is-active cron", "false"):
            self.assertTrue(is_excluded(cmd), cmd)
            out = error_driven_route(cmd, use_zsh=False)
            self.assertEqual(out["label"], "command", cmd)
            self.assertEqual(out["via"], "error:excluded-nonzero", cmd)

    def test_usage_whitelist_triggers(self):
        out = error_driven_route("git --not-a-flag", use_zsh=False)
        self.assertEqual(out["label"], "query")
        self.assertEqual(out["via"], "error:usage")

    def test_first_token_skips_wrappers(self):
        self.assertEqual(first_token("sudo apt update"), "apt")
        self.assertEqual(first_token("FOO=1 BAR=2 git status"), "git")
        self.assertEqual(first_token("env FOO=bar ls -la"), "ls")

    def test_destructive_detection(self):
        for d in ("rm -rf /tmp/x", "sudo mkfs.ext4 /dev/sdb1",
                  "git reset --hard HEAD", "docker system prune -f",
                  "dd if=/dev/zero of=/dev/sda", "terraform destroy"):
            self.assertTrue(is_destructive(d), d)
        for s in ("git status", "ls -la", "how do I undo this"):
            self.assertFalse(is_destructive(s), s)

    def test_never_executes(self):
        # The simulator must not contain execution primitives (zsh -n via
        # subprocess with a temp file is the only allowed subprocess use).
        with open(os.path.join(ROOT, "src", "error_driven.py")) as f:
            src = f.read()
        for prim in (r"\bos\.system\s*\(", r"\bpopen\s*\(",
                      r"\bos\.exec", r"\bos\.spawn", r"\beval\s*\(",
                      r"__import__", r"\bimport\s+socket\b",
                      r"\bimport\s+urllib", r"\bimport\s+requests\b",
                      r"\bimport\s+openai\b", r"\bimport\s+torch\b",
                      r"\bimport\s+sklearn\b"):
            self.assertIsNone(re.search(prim, src),
                              f"error_driven.py must not contain {prim}")
        # Proof by action: routing a destructive-looking line must not
        # create, delete, or change anything.
        marker = os.path.join(ROOT, "data",
                              ".error-driven-noexec-probe")
        if os.path.exists(marker):
            os.unlink(marker)
        error_driven_route(f"touch {marker}", use_zsh=False)
        error_driven_route("rm -rf /tmp/ash-noexec-probe-xyz", use_zsh=False)
        self.assertFalse(os.path.exists(marker))

    def test_deterministic(self):
        a = error_driven_route("how do I undo last commit", use_zsh=False)
        b = error_driven_route("how do I undo last commit", use_zsh=False)
        self.assertEqual(a, b)

    def test_comparison_contract(self):
        rep, _, _ = run_comparison(seed=7, use_zsh=False,
                                   max_latency_lines=200)
        for key in ("hybrid_full", "error_full", "hybrid_balanced",
                    "error_balanced", "hybrid_lowband", "error_lowband",
                    "hybrid_calibration", "error_trigger_dist",
                    "stress_stream", "hybrid_latency", "error_latency",
                    "hybrid_full_sidefx", "error_full_sidefx",
                    "hybrid_full_coverage", "error_full_coverage"):
            self.assertIn(key, rep, key)
        # Same split, same lines: both designs scored on identical n.
        self.assertEqual(rep["hybrid_full"]["n"], rep["error_full"]["n"])
        self.assertEqual(rep["hybrid_balanced"]["n"],
                         rep["error_balanced"]["n"])
        self.assertLess(rep["hybrid_full"]["fp_rate"], 0.005)


if __name__ == "__main__":
    unittest.main()
