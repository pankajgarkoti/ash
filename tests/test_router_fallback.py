import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
import router_fallback as RF  # noqa: E402


def toy_router(mapping):
    def route(t):
        lab = mapping.get(t, "command")
        return {"label": lab, "confidence": 0.9, "via": "toy"}
    return route


class TestGates(unittest.TestCase):
    def test_nl_shape_passes_plain_question(self):
        ok, why = RF.nl_shape_ok("how do I undo the last commit")
        self.assertTrue(ok, why)
        ok, _ = RF.nl_shape_ok("Who was deputy commander to Mountbatten?")
        self.assertTrue(ok)

    def test_nl_shape_blocks_known_command_first(self):
        ok, why = RF.nl_shape_ok("git status --short")
        self.assertFalse(ok)
        self.assertEqual(why, "known-command-first")

    def test_nl_shape_blocks_shell_operators(self):
        for t, _ in [("a | b", 0), ("FOO=1 bar", 0), ("ls /tmp/x", 0),
                     ("echo a && echo b", 0), ("find . -name x", 0)]:
            ok, why = RF.nl_shape_ok(t)
            self.assertFalse(ok, (t, why))

    def test_nl_shape_blocks_single_token(self):
        ok, why = RF.nl_shape_ok("urxvt")
        self.assertFalse(ok)
        self.assertEqual(why, "no-nl-evidence")

    def test_destructive_guard(self):
        self.assertEqual(RF.is_destructive("rm -rf /tmp/x"), "rm")
        self.assertEqual(RF.is_destructive("sudo apt update"), "sudo/su/doas")
        self.assertEqual(RF.is_destructive("git push --force origin main"),
                         "git-push-force")
        self.assertIsNone(RF.is_destructive("how do I undo the last commit"))

    def test_chain_prior_success(self):
        self.assertTrue(RF.chain_prior_success("git status && echo done"))
        self.assertFalse(RF.chain_prior_success("how do I undo it"))
        self.assertFalse(RF.chain_prior_success("please reboot the pi"))


class TestSimulation(unittest.TestCase):
    def test_never_executes(self):
        src = open(os.path.join(os.path.dirname(__file__), "..", "src",
                                "router_fallback.py")).read()
        for banned in ("import subprocess", "from subprocess", "os.system(",
                       "os.popen(", "os.exec", "os.spawn", "Popen(",
                       "subprocess.", "check_output", "check_call"):
            self.assertNotIn(banned, src)

    def test_query_simulates_notfound(self):
        code, kind = RF.simulate_exit("how do I undo the last commit",
                                      "query")
        self.assertEqual((code, kind), (127, "notfound127"))

    def test_clean_command_simulates_ok(self):
        code, kind = RF.simulate_exit("git status --short", "command")
        self.assertEqual((code, kind), (0, "ok"))

    def test_routine_nonzero_class(self):
        code, kind = RF.simulate_exit("grep foo bar.txt", "command")
        self.assertEqual((code, kind), (1, "routine_nonzero1"))

    def test_template_command_is_usage_error(self):
        code, kind = RF.simulate_exit(
            "dos2unix {{path}} {{file}}", "command")
        self.assertEqual(kind, "usage2")

    def test_destructive_would_run(self):
        code, kind = RF.simulate_exit("rm -rf /tmp/x", "command")
        self.assertEqual(kind, "would-run")


class TestVariants(unittest.TestCase):
    def test_narrow_rescues_plain_query(self):
        save, reason = RF.fallback_decision(
            "how do I undo the last commit", "query", "narrow")
        self.assertTrue(save)
        self.assertEqual(reason, "narrow-rescue")

    def test_narrow_excludes_routine_nonzero(self):
        save, reason = RF.fallback_decision("grep foo bar.txt", "command",
                                            "narrow")
        self.assertFalse(save)
        self.assertEqual(reason, "routine-nonzero-excluded")

    def test_any_variants_include_routine_nonzero(self):
        for v in ("any", "any_guarded", "any_agent"):
            save, _ = RF.fallback_decision("grep foo bar.txt", "command", v)
            self.assertTrue(save, v)

    def test_guards_hold_for_narrow_and_guarded(self):
        for v in ("narrow", "any_guarded"):
            save, reason = RF.fallback_decision("rm -rf /tmp/x", "command",
                                                v)
            self.assertFalse(save, (v, reason))

    def test_any_and_any_agent_fire_identically(self):
        texts = ["how do I undo the last commit", "grep foo bar.txt",
                 "git status --short", "urxvt",
                 "dos2unix {{path}} {{file}}",
                 "SSH into the pi and reboot it"]
        for t in texts:
            for lab in ("command", "query"):
                a = RF.fallback_decision(t, lab, "any")
                b = RF.fallback_decision(t, lab, "any_agent")
                self.assertEqual(a[0], b[0], (t, lab))

    def test_router_only_never_rescues(self):
        save, _ = RF.fallback_decision("how do I undo the last commit",
                                       "query", "router_only")
        self.assertFalse(save)


class TestAttested(unittest.TestCase):
    def setUp(self):
        self._prev = set(RF._LOCAL["tokens"])
        RF._LOCAL["tokens"] = {"sleep", "volta", "tldr"}

    def tearDown(self):
        RF._LOCAL["tokens"] = self._prev

    def test_attested_command_simulates_ok(self):
        code, kind = RF.simulate_exit("sleep 500", "command")
        self.assertEqual((code, kind), (0, "ok"))

    def test_attested_blocks_nl_gate(self):
        ok, why = RF.nl_shape_ok("sleep 500")
        self.assertFalse(ok)
        self.assertEqual(why, "known-command-first")

    def test_attested_first_query_is_usage_error(self):
        code, kind = RF.simulate_exit("volta help me", "query")
        self.assertEqual(kind, "usage2")

    def test_unattested_still_fails(self):
        code, kind = RF.simulate_exit("my_program --help", "command")
        self.assertEqual((code, kind), (127, "notfound127"))

    def test_build_attested_train_only(self):
        tr = [{"text": "foo bar", "label": "command"},
              {"text": "foo baz", "label": "command"},
              {"text": "foo qux", "label": "query"}]
        self.assertEqual(RF.build_attested(tr, min_count=2), {"foo"})
        self.assertEqual(RF.build_attested(tr, min_count=3), set())


class TestEndToEnd(unittest.TestCase):
    def test_combo_accounting(self):
        recs = [
            {"text": "git status", "label": "command"},          # ok, no fb
            {"text": "grep foo bar.txt", "label": "command"},    # routine 1
            {"text": "how do I undo the last commit",
             "label": "query"},                                   # rescue
            {"text": "urxvt", "label": "command"},               # 127, single
        ]
        route = toy_router({"git status": "command",
                            "grep foo bar.txt": "command",
                            "how do I undo the last commit": "command",
                            "urxvt": "command"})
        n = RF.evaluate_combo(route, recs, "narrow")
        self.assertEqual(n["rescued"], 1)
        self.assertEqual(n["fn"], 0)  # urxvt is a command here, not a query
        self.assertEqual(n["fp_fallback"], 0)  # single token never rescues
        a = RF.evaluate_combo(route, recs, "any_agent")
        self.assertEqual(a["fp_fallback"], 2)  # grep + urxvt
        self.assertIn("routine_nonzero1", a["agent_context"])
        self.assertEqual(a["agent_context"]["routine_nonzero1"], 1)

    def test_determinism(self):
        recs = [{"text": "how do I undo the last commit", "label": "query"},
                {"text": "grep foo bar.txt", "label": "command"}]
        route = toy_router({"how do I undo the last commit": "command",
                            "grep foo bar.txt": "command"})
        self.assertEqual(RF.evaluate_combo(route, recs, "any_agent"),
                         RF.evaluate_combo(route, recs, "any_agent"))


if __name__ == "__main__":
    unittest.main()
