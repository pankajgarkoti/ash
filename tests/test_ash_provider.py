"""Direct provider client: framing, credential handling, no secret exposure.

Every remote call is stubbed through ash_provider._urlopen; no test touches
the network or the real opencode credential store.
"""
import contextlib
import io
import json
import os
import sqlite3
import stat
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
import ash_agent  # noqa: E402
import ash_provider  # noqa: E402
import ash_shell  # noqa: E402

FAKE_KEY = "TESTKEY-ash-never-print-5150"


def fake_response(content):
    class Resp:
        def read(self):
            return json.dumps({
                "choices": [{"message": {"role": "assistant",
                                         "content": content},
                             "finish_reason": "stop"}],
                "usage": {},
            }).encode()

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False
    return Resp()


class StubHTTP:
    """Records one request and returns a fixed content string."""

    def __init__(self, content="reply: stub ok"):
        self.content = content
        self.requests = []

    def __call__(self, req, timeout=None):
        self.requests.append({
            "url": req.full_url,
            "headers": dict(req.headers),
            "body": json.loads(req.data.decode()),
            "timeout": timeout,
        })
        return fake_response(self.content)


def make_store(tmp, value=FAKE_KEY, mode=0o600):
    """A private credential store holding one opencode-go row."""
    path = Path(tmp) / "cred.db"
    con = sqlite3.connect(str(path))
    con.execute("create table credential (value text, integration_id text,"
                " active int, time_updated text)")
    con.execute("insert into credential values (?, 'opencode-go', 1, 't')",
                (value,))
    con.commit()
    con.close()
    os.chmod(path, mode)
    return str(path)


class DirectProviderTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = mock.patch.dict(os.environ, {
            "OPENCODE_API_KEY": "",
            "ASH_OPENCODE_DB": str(Path(self.tmp.name) / "absent.db"),
            "ASH_AGENT_MODEL": "",
            "ASH_PROVIDER_MODE": "",
            "ASH_OFFLINE": "",
            "ASH_AGENT_TIMEOUT": "30",
        })
        self.env.start()
        self.addCleanup(self.env.stop)

    # ---- request framing ------------------------------------------------- #

    def test_direct_request_framing_with_stub_http(self):
        stub = StubHTTP()
        with mock.patch.object(ash_provider, "_urlopen", stub):
            out = ash_provider.DirectProvider(key=FAKE_KEY).call("cwd=/tmp\nTURN 1: ni_command text=who are you")
        self.assertEqual(out, "reply: stub ok")
        self.assertEqual(len(stub.requests), 1)      # exactly one call
        req = stub.requests[0]
        self.assertEqual(req["url"],
                         "https://opencode.ai/inference/go/openai/v1/chat/completions")
        self.assertEqual(req["headers"]["Authorization"], "Bearer " + FAKE_KEY)
        self.assertTrue(req["headers"]["X-opencode-session"].startswith("ash-"))
        self.assertEqual(req["timeout"], 30)
        body = req["body"]
        self.assertEqual(body["model"], "glm-5.3")
        self.assertEqual(body["reasoning_effort"], "high")
        system, user = body["messages"]
        self.assertEqual(system["role"], "system")
        self.assertEqual(user["role"], "user")
        self.assertIn("You are ash", system["content"])
        self.assertIn("propose:", system["content"])
        self.assertIn("done", system["content"])
        self.assertEqual(user["content"],
                         "cwd=/tmp\nTURN 1: ni_command text=who are you")
        self.assertNotIn("You are ash", user["content"])

    def test_model_spec_parsing(self):
        self.assertEqual(ash_provider.resolve_model_spec("opencode-go/glm-5.3#high"),
                         ("glm-5.3", "high"))
        self.assertEqual(ash_provider.resolve_model_spec("glm-5.3#max"),
                         ("glm-5.3", "max"))
        with mock.patch.dict(os.environ, {"ASH_AGENT_MODEL": "glm-5.3-flash#low"}):
            self.assertEqual(ash_provider.resolve_model_spec(),
                             ("glm-5.3-flash", "low"))
        with self.assertRaises(ash_provider.ProviderError):
            ash_provider.resolve_model_spec("bad model id!")

    def test_parse_content_variants(self):
        self.assertEqual(ash_provider.parse_content(
            {"choices": [{"message": {"content": "reply: hi"}}]}), "reply: hi")
        self.assertEqual(ash_provider.parse_content(
            {"choices": [{"message": {"content": [
                {"type": "text", "text": "reply: "},
                {"type": "text", "text": "part two"},
            ]}}]}), "reply: part two")
        with self.assertRaises(ash_provider.ProviderError):
            ash_provider.parse_content({"choices": [{"message":
                                                     {"content": "  "}}]})
        with self.assertRaises(ash_provider.ProviderError):
            ash_provider.parse_content({"choices": []})
        # reasoning content is ignored, never shown as the answer
        self.assertEqual(ash_provider.parse_content(
            {"choices": [{"message": {"reasoning_content": "thinking...",
                                     "content": "reply: visible"}}]}),
            "reply: visible")

    # ---- credential handling, no secrets --------------------------------- #

    def test_env_key_wins_over_store_and_json_value_is_unwrapped(self):
        store = make_store(self.tmp.name, value=json.dumps(
            {"OPENCODE_API_KEY": "STORED-" + FAKE_KEY}))
        with mock.patch.dict(os.environ, {"ASH_OPENCODE_DB": store}):
            self.assertEqual(ash_provider.stored_api_key(),
                             "STORED-" + FAKE_KEY)
        with mock.patch.dict(os.environ, {"OPENCODE_API_KEY": FAKE_KEY,
                                          "ASH_OPENCODE_DB": store}):
            self.assertEqual(ash_provider.stored_api_key(), FAKE_KEY)

    def test_world_readable_store_is_refused_without_leaking(self):
        store = make_store(self.tmp.name, mode=0o644)
        with mock.patch.dict(os.environ, {"ASH_OPENCODE_DB": store}):
            with self.assertRaises(ash_provider.AuthUnavailable) as ctx:
                ash_provider.stored_api_key()
        self.assertNotIn(FAKE_KEY, str(ctx.exception))

    def test_missing_store_and_missing_row_are_explicit(self):
        with self.assertRaises(ash_provider.AuthUnavailable):
            ash_provider.stored_api_key()
        empty = make_store(self.tmp.name, value="")
        with mock.patch.dict(os.environ, {"ASH_OPENCODE_DB": empty}):
            with self.assertRaises(ash_provider.AuthUnavailable):
                ash_provider.stored_api_key()

    def test_no_secret_in_output_or_request_body(self):
        captured_out, captured_err = io.StringIO(), io.StringIO()
        stub = StubHTTP()
        with contextlib.redirect_stdout(captured_out), \
             contextlib.redirect_stderr(captured_err), \
             mock.patch.object(ash_provider, "_urlopen", stub):
            provider = ash_provider.DirectProvider(key=FAKE_KEY)
            self.assertEqual(provider.call("cwd=/tmp"), "reply: stub ok")
        visible = (captured_out.getvalue() + captured_err.getvalue() +
                   json.dumps(stub.requests[0]["body"]))
        self.assertNotIn(FAKE_KEY, visible)
        self.assertIn(FAKE_KEY, stub.requests[0]["headers"]["Authorization"])

    def test_error_paths_never_carry_the_key(self):
        def raising(req, timeout=None):
            raise urllib.error.HTTPError(
                req.full_url, 500, "server error", {}, io.BytesIO(b"{}"))

        captured_err = io.StringIO()
        with contextlib.redirect_stderr(captured_err), \
             mock.patch.object(ash_provider, "_urlopen", raising):
            with self.assertRaises(ash_provider.ProviderError) as ctx:
                ash_provider.DirectProvider(key=FAKE_KEY).call("cwd=/tmp")
        self.assertNotIn(FAKE_KEY, str(ctx.exception))
        self.assertNotIn(FAKE_KEY, captured_err.getvalue())
        self.assertIn("500", str(ctx.exception))

    def test_offline_refuses_direct_call(self):
        with mock.patch.dict(os.environ, {"ASH_OFFLINE": "1"}):
            with self.assertRaises(ash_provider.OfflineError):
                ash_provider.DirectProvider(key=FAKE_KEY).call("cwd=/tmp")

    # ---- who are you: system framing ------------------------------------- #

    def test_system_prompt_states_the_ash_identity_and_protocol(self):
        prompt = ash_provider.SYSTEM_PROMPT
        self.assertIn("You are ash", prompt)
        self.assertIn("not an OpenCode harness", prompt)
        for tag in ("reply:", "propose:", "state:", "done"):
            self.assertIn(tag, prompt)
        # Tightened after the playground drive: no repeated replies, no
        # typographic dashes, and a done turn must state the outcome first.
        self.assertIn("Never repeat a reply you already gave", prompt)
        self.assertIn("Before done, always emit one short reply stating "
                      "the outcome", prompt)
        self.assertIn("Never use em dashes or en dashes", prompt)
        # Prior context is past state: verify live before deciding.
        self.assertIn("Prior context describes past states", prompt)
        self.assertIn("first verify live state with a read command", prompt)
        self.assertIn("never in a prior-context summary", prompt)
        self.assertIn("Act on fresh evidence immediately", prompt)
        self.assertIn("Batch your work", prompt)
        # Unresolved referents are asked about, never invented.
        self.assertIn("Never invent file contents or command text", prompt)
        self.assertIn("reply by asking which file it means", prompt)
        self.assertIn("never a substitute", prompt)

    def test_system_prompt_final_reply_is_a_sentence_not_raw_output(self):
        prompt = ash_provider.SYSTEM_PROMPT
        self.assertIn("one short plain sentence stating the result", prompt)
        self.assertIn("scratch/note.txt now has 3 lines", prompt)
        self.assertIn("Never echo raw command output as the whole final reply",
                      prompt)
        self.assertNotIn("reply with that exact output value", prompt)

    def test_data_only_prompt_has_no_identity_instructions(self):
        self.tmp2 = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp2.cleanup)
        with mock.patch.dict(os.environ, {
                "ASH_SESSIONS_DIR": str(Path(self.tmp2.name) / "s"),
                "ASH_TRANSCRIPT_DIR": str(Path(self.tmp2.name) / "k")}):
            ash_agent.append_event("framing", {"ts": "2026-12-02T00:00:00.000+05:30",
                                               "kind": "command_start",
                                               "text": "who are you"})
            data = ash_agent.build_prompt("framing", include_header=False)
            legacy = ash_agent.build_prompt("framing")
        self.assertIn("cwd=", data)
        self.assertIn("who are you", data)
        self.assertIn("DATA", data)
        self.assertNotIn("You are ash", data)
        self.assertIn("You are ash", legacy)

    def test_run_passes_data_only_prompts_to_system_framed_providers(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)

        class SysFramed:
            system_framed = True

            def __init__(self):
                self.prompts = []

            def call(self, prompt):
                self.prompts.append(prompt)
                return "reply: I am ash\ndone"

        provider = SysFramed()
        with mock.patch.dict(os.environ, {
                "ASH_SESSIONS_DIR": str(Path(tmp.name) / "s"),
                "ASH_TRANSCRIPT_DIR": str(Path(tmp.name) / "k")}):
            ash_agent.run("framing-run", provider=provider,
                          stream=io.StringIO(), level="L1", trigger="?")

        self.assertTrue(provider.prompts)
        for prompt in provider.prompts:
            self.assertNotIn("You are ash", prompt)
            self.assertIn("cwd=", prompt)

    # ---- selection and fallback ------------------------------------------- #

    def test_make_provider_prefers_direct_and_falls_back_explicitly(self):
        with mock.patch.dict(os.environ, {"OPENCODE_API_KEY": FAKE_KEY}):
            provider = ash_agent.make_provider()
            self.assertIsInstance(provider, ash_provider.DirectProvider)
            self.assertEqual((provider.model_id, provider.effort),
                             ("glm-5.3", "high"))
        with mock.patch.dict(os.environ, {"ASH_PROVIDER_MODE": "cli"}):
            self.assertIsInstance(ash_agent.make_provider(),
                                  ash_agent.OpencodeProvider)
        # No credential anywhere: automatic CLI fallback, announced, no secret.
        captured_err = io.StringIO()
        with contextlib.redirect_stderr(captured_err):
            provider = ash_agent.make_provider()
        self.assertIsInstance(provider, ash_agent.OpencodeProvider)
        self.assertIn("falling back to the opencode CLI wrapper",
                      captured_err.getvalue())
        self.assertNotIn(FAKE_KEY, captured_err.getvalue())

    def test_shell_path_replaces_injected_cli_wrapper_with_direct(self):
        class CliWrapper:                      # like the fork bridge's provider
            def call(self, prompt):
                raise AssertionError("CLI wrapper must not be used")

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = make_store(tmp.name)
        stub = StubHTTP("reply: I am ash, the assistant in your zsh.\ndone")
        with mock.patch.dict(os.environ, {
                "ASH_SESSIONS_DIR": str(Path(tmp.name) / "s"),
                "ASH_TRANSCRIPT_DIR": str(Path(tmp.name) / "k"),
                "ASH_OPENCODE_DB": store}), \
             mock.patch.object(ash_provider, "_urlopen", stub):
            out = io.StringIO()
            ash_shell.ask("? who are you", "direct-ask",
                          decision=json.dumps({"label": "query",
                                               "confidence": 0.9}),
                          provider=CliWrapper(), stream=out)
        self.assertEqual(len(stub.requests), 1)
        self.assertIn("I am ash", out.getvalue())
        self.assertNotIn(FAKE_KEY, out.getvalue())

    def test_shell_path_keeps_test_doubles_and_explicit_cli(self):
        class Double:
            test_provider = True

            def __init__(self):
                self.calls = 0

            def call(self, prompt):
                self.calls += 1
                return "reply: from double"

        double = Double()
        with mock.patch.dict(os.environ, {"OPENCODE_API_KEY": FAKE_KEY}):
            self.assertIs(ash_shell.resolve_provider(double), double)
            self.assertIsInstance(ash_shell.resolve_provider(None),
                                  ash_provider.DirectProvider)
        wrapper = type("Wrapper", (), {"call": staticmethod(
            lambda prompt: "reply: from wrapper")})()
        with mock.patch.dict(os.environ, {"ASH_PROVIDER_MODE": "cli"}):
            self.assertIs(ash_shell.resolve_provider(wrapper), wrapper)
        with mock.patch.dict(os.environ, {"ASH_PROVIDER_MODE": "opencode",
                                         "OPENCODE_API_KEY": FAKE_KEY}):
            # the official provider replaces an injected wrapper when auth exists
            replaced = ash_shell.resolve_provider(wrapper)
            self.assertIsInstance(replaced, ash_provider.DirectProvider)
            self.assertEqual((replaced.model_id, replaced.effort),
                             ("glm-5.3", "high"))
        # no credential: the injected provider stays in place
        with mock.patch.dict(os.environ, {"OPENCODE_API_KEY": "",
                                          "ASH_OPENCODE_DB":
                                          "/nonexistent/cred.db"}):
            self.assertIs(ash_shell.resolve_provider(wrapper), wrapper)

    def test_cli_flag_and_print_prompt_keep_direct_default(self):
        with mock.patch.dict(os.environ, {"OPENCODE_API_KEY": FAKE_KEY}), \
             mock.patch.object(ash_agent, "run") as run:
            self.assertEqual(ash_agent.main(["--session", "x"]), 0)
        provider = run.call_args.kwargs.get("provider")
        self.assertIsNone(provider)      # run() resolves the direct default



if __name__ == "__main__":
    unittest.main()
