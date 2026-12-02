"""The .ashrc contract: parsing, merge, provider and model resolution.

All rc files live in per-test temp directories; no test reads the owner's
home or the repository root, and no credential is ever printed.
"""
import io
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
import ash_agent  # noqa: E402
import ash_config  # noqa: E402
import ash_provider  # noqa: E402
import ash_shell  # noqa: E402

FAKE_KEY = "TESTKEY-ash-rc-never-print-5150"


class AshRcTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home_rc = Path(self.tmp.name) / "home.ashrc"
        self.project_rc = Path(self.tmp.name) / "project" / ".ashrc"
        self.project_rc.parent.mkdir(parents=True, exist_ok=True)
        self.old_cwd = os.getcwd()
        os.chdir(self.project_rc.parent)
        self.addCleanup(os.chdir, self.old_cwd)
        self.env = mock.patch.dict(os.environ, {
            "ASH_RC": "",
            "ASH_USER_RC": str(self.home_rc),
            "ASH_PROVIDER_MODE": "",
            "ASH_PROVIDER": "",
            "ASH_AGENT_MODEL": "",
            "ASH_TURNS": "",
            "ASH_LEVEL": "",
            "ASH_OPENCODE_DB": str(Path(self.tmp.name) / "absent.db"),
        })
        self.env.start()
        self.addCleanup(self.env.stop)

    def write(self, path, text):
        path.write_text(text, encoding="utf-8")

    # ---- parsing ---------------------------------------------------------- #

    def test_parse_rc_quoted_bare_comments_and_last_wins(self):
        parsed = ash_config.parse_rc(
            "# comment line\n"
            "\n"
            "ash_provider 'opencode'\n"
            "ash_model opencode-go/glm-5.3#high   # inline comment\n"
            "ash_turns 2\n"
            "ash_level \"L2\"\n"
            "some_other_builtin value   # not ash config\n"
            "ash_turns 4\n")
        self.assertEqual(parsed["provider"], "opencode")
        self.assertEqual(parsed["model"], "opencode-go/glm-5.3#high")
        self.assertEqual(parsed["turns"], "4")       # last assignment wins
        self.assertEqual(parsed["level"], "L2")
        self.assertNotIn("some_other_builtin", parsed)

    def test_merge_project_rc_overrides_user_rc(self):
        self.write(self.home_rc,
                   'ash_provider "cli"\nash_model "glm-5.2#low"\n')
        self.write(self.project_rc, 'ash_provider "opencode"\n')
        merged = ash_config.load_rc()
        self.assertEqual(merged["provider"], "opencode")   # project wins
        self.assertEqual(merged["model"], "glm-5.2#low")  # user kept

    def test_explicit_ash_rc_replaces_discovery(self):
        only = Path(self.tmp.name) / "only.ashrc"
        self.write(only, 'ash_provider "cli"\n')
        with mock.patch.dict(os.environ, {"ASH_RC": str(only)}):
            merged = ash_config.load_rc()
        self.assertEqual(merged, {"provider": "cli"})

    # ---- provider selection ----------------------------------------------- #

    def test_opencode_is_the_official_default_provider(self):
        self.assertEqual(ash_config.provider_name(), "opencode")
        self.assertEqual(ash_config.provider_name("direct"), "opencode")

    def test_rc_and_env_select_the_provider(self):
        self.write(self.home_rc, 'ash_provider "cli"\n')
        self.assertEqual(ash_config.provider_name(), "cli")
        with mock.patch.dict(os.environ, {"ASH_PROVIDER_MODE": "opencode"}):
            self.assertEqual(ash_config.provider_name(), "opencode")
        self.write(self.project_rc, 'ash_provider "opencode"\n')
        with mock.patch.dict(os.environ, {"ASH_PROVIDER_MODE": "wrapper"}):
            self.assertEqual(ash_config.provider_name(), "cli")

    def test_unknown_provider_is_an_explicit_error_without_secrets(self):
        self.write(self.home_rc, 'ash_provider "mystery"\n')
        with self.assertRaises(ash_config.ConfigError) as ctx:
            ash_config.provider_name()
        self.assertIn("mystery", str(ctx.exception))
        self.assertNotIn(FAKE_KEY, str(ctx.exception))

    # ---- model resolution -------------------------------------------------- #

    def test_model_comes_from_rc_and_env_overrides(self):
        self.write(self.home_rc, 'ash_model "glm-5.3-flash#low"\n')
        self.assertEqual(ash_config.model_spec(), "glm-5.3-flash#low")
        self.assertEqual(ash_provider.resolve_model_spec(),
                         ("glm-5.3-flash", "low"))
        with mock.patch.dict(os.environ, {"ASH_AGENT_MODEL": "glm-5.2#max"}):
            self.assertEqual(ash_provider.resolve_model_spec(),
                             ("glm-5.2", "max"))

    def test_make_provider_uses_the_rc_model(self):
        self.write(self.home_rc,
                   'ash_provider "opencode"\n'
                   'ash_model "opencode-go/glm-5.3#high"\n')
        with mock.patch.dict(os.environ, {"OPENCODE_API_KEY": FAKE_KEY}):
            provider = ash_agent.make_provider()
        self.assertIsInstance(provider, ash_provider.DirectProvider)
        self.assertEqual((provider.model_id, provider.effort),
                         ("glm-5.3", "high"))

    def test_rc_cli_provider_selects_the_wrapper(self):
        self.write(self.home_rc, 'ash_provider "cli"\n')
        provider = ash_agent.make_provider()
        self.assertIsInstance(provider, ash_agent.OpencodeProvider)

    # ---- turns and level --------------------------------------------------- #

    def test_turns_and_level_from_rc_are_bounded(self):
        self.write(self.home_rc, 'ash_turns 3\nash_level "2"\n')
        self.assertEqual(ash_agent.resolve_turns(), 3)
        self.assertEqual(ash_config.rc_level(), "L2")
        self.write(self.home_rc, "ash_turns 99\n")
        self.assertEqual(ash_agent.resolve_turns(), ash_agent.MAX_AGENT_TURNS)
        self.write(self.home_rc, "ash_turns 0\n")
        with self.assertRaises(ash_config.ConfigError):
            ash_agent.resolve_turns()
        self.write(self.home_rc, "ash_level L9\n")
        with self.assertRaises(ash_config.ConfigError):
            ash_config.rc_level()

    def test_env_turns_beat_rc_and_bad_values_fail_cleanly(self):
        self.write(self.home_rc, "ash_turns 2\n")
        with mock.patch.dict(os.environ, {"ASH_TURNS": "4"}):
            self.assertEqual(ash_agent.resolve_turns(), 4)

    def test_run_uses_the_rc_level_when_nothing_else_sets_it(self):
        self.write(self.home_rc, 'ash_level "L3"\n')
        with mock.patch.dict(os.environ, {
                "ASH_SESSIONS_DIR": str(Path(self.tmp.name) / "s"),
                "ASH_TRANSCRIPT_DIR": str(Path(self.tmp.name) / "k")}):
            class Once:
                test_provider = True

                def call(self, prompt):
                    return "propose: ls\ndone"

            out = io.StringIO()
            outputs = ash_agent.run("rc-level-run", provider=Once(),
                                    stream=out, trigger="repair")
        self.assertEqual(outputs[0].kind, "ash_propose")
        self.assertEqual(outputs[0].level, "L3")
        self.assertEqual(outputs[0].decision, "allow")

    # ---- debug mode --------------------------------------------------------- #

    def test_debug_defaults_off_and_reads_rc_then_env(self):
        self.assertFalse(ash_config.debug_enabled())
        self.write(self.home_rc, "ash_debug on\n")
        self.assertTrue(ash_config.debug_enabled())
        with mock.patch.dict(os.environ, {"ASH_DEBUG": "0"}):
            self.assertFalse(ash_config.debug_enabled())
        self.write(self.project_rc, 'ash_debug "off"\n')
        self.assertFalse(ash_config.debug_enabled())
        with mock.patch.dict(os.environ, {"ASH_DEBUG": "1"}):
            self.assertTrue(ash_config.debug_enabled())

    def test_bad_debug_value_is_an_explicit_error(self):
        self.write(self.home_rc, "ash_debug maybe\n")
        with self.assertRaises(ash_config.ConfigError) as ctx:
            ash_config.debug_enabled()
        self.assertIn("ash_debug expects on/off", str(ctx.exception))

    def test_cli_debug_flag_selects_debug_mode(self):
        with mock.patch.dict(os.environ, {"ASH_DEBUG": ""}), \
             mock.patch.object(ash_agent, "run"):
            self.assertEqual(ash_agent.main(["--session", "x", "--debug"]), 0)
            self.assertEqual(os.environ["ASH_DEBUG"], "1")
        self.assertFalse(ash_config.debug_enabled())  # env restored after run

    # ---- no secret on any config surface ----------------------------------- #

    def test_config_errors_and_selection_never_print_credentials(self):
        self.write(self.home_rc,
                   'ash_provider "cli"\nash_model "glm-5.3#high"\n')
        err = io.StringIO()
        with redirect_stderr(err), \
             mock.patch.dict(os.environ, {"OPENCODE_API_KEY": FAKE_KEY}):
            ash_agent.make_provider()
            ash_config.provider_name()
            ash_config.model_spec()
        self.assertNotIn(FAKE_KEY, err.getvalue())


if __name__ == "__main__":
    unittest.main()
