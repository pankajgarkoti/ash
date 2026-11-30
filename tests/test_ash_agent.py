"""Reply-only agent loop v0. Every provider here is fake: no network, no shell."""
import json
import os
import shlex
import subprocess
import sys
import tempfile
import unittest

# Constructed at runtime so secret scanners do not see a token-shaped literal.
_FAKE_GH_TOKEN = "ghp_" + "abcdefghijklmnopqrstuvwxyz012345"
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
import ash_agent  # noqa: E402


class FakeProvider:
    """Scripted one-shot provider. Records the exact prompt it was given."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.prompts = []
        self.calls = 0

    def call(self, prompt):
        self.prompts.append(prompt)
        self.calls += 1
        return self.responses.pop(0) if self.responses else "done"


class AgentLoopTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = mock.patch.dict(os.environ, {
            "ASH_SESSIONS_DIR": str(Path(self.tmp.name) / "sessions"),
            "ASH_TRANSCRIPT_DIR": str(Path(self.tmp.name) / "legacy"),
            "ASH_AGENT_MODEL": "",
            "ASH_AGENT_PROVIDER": "",
            "ASH_OFFLINE": "",
            "ASH_CONTEXT_TURNS": "20",
            "ASH_PROMPT_MAX_CHARS": "12000",
        })
        self.env.start()
        self.addCleanup(self.env.stop)
        self.session = "test-session-1"

    def write(self, kind, **fields):
        event = {"ts": f"2026-11-30T00:00:{len(self.events):02d}.000+05:30",
                 "kind": kind, **fields}
        ash_agent.append_event(self.session, event)
        return event

    @property
    def events(self):
        return ash_agent.read_events(self.session)

    def transcript(self):
        path = ash_agent.transcript_path(self.session)
        return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]

    # ---- protocol -------------------------------------------------------- #

    def test_parse_protocol_and_reply_only_plan(self):
        raw = ("ignore this prose\n"
               "propose: rm -rf /tmp/ash\n"
               "  continuation of proposal\n"
               "state: export FOO=bar\n"
               "reply: use git stash instead\n"
               "done\n"
               "trailing junk")
        actions = ash_agent.parse_protocol(raw)
        self.assertEqual([a.kind for a in actions],
                         ["propose", "state", "reply", "done"])
        self.assertIn("continuation", actions[0].text)

        outputs = ash_agent.plan(actions)
        self.assertEqual([o.kind for o in outputs],
                         ["agent_action_log", "agent_action_log", "ash_reply",
                          "agent_action_log"])
        self.assertEqual(outputs[2].text, "use git stash instead")
        for out in outputs:
            if out.kind != "ash_reply":
                self.assertFalse(out.acted)
                self.assertNotEqual(out.kind, "ash_reply")

    def test_reply_is_shell_escaped_one_line(self):
        line = ash_agent.format_ash_reply("it's a 'test'; $(rm -rf /) \nnext")
        self.assertEqual(len(line.splitlines()), 1)
        self.assertEqual(shlex.split(line)[0], "ash_reply")
        self.assertEqual(shlex.split(line)[1],
                         "it's a 'test'; $(rm -rf /) \\nnext")

    # ---- the core proof: propose/state are never executed ---------------- #

    def test_propose_state_done_are_logged_and_never_executed(self):
        provider = FakeProvider(
            "propose: rm -rf /tmp/ash\nstate: export ASH_EVIL=1\ndone\n")
        with mock.patch.object(ash_agent.subprocess, "run",
                               side_effect=AssertionError("shell executed!")), \
             mock.patch.object(ash_agent.subprocess, "Popen",
                               side_effect=AssertionError("shell executed!")), \
             mock.patch.object(os, "system",
                               side_effect=AssertionError("shell executed!")), \
             mock.patch.object(ash_agent, "OpencodeProvider",
                               side_effect=AssertionError("network used!")):
            from io import StringIO
            out = StringIO()
            ash_agent.run(self.session, provider=provider, stream=out)

        self.assertEqual(out.getvalue(), "")           # no reply emitted
        rows = self.transcript()
        self.assertTrue(rows)
        self.assertEqual({r["kind"] for r in rows}, {"agent_action"})
        self.assertEqual({r["action"] for r in rows}, {"propose", "state", "done"})
        self.assertTrue(all(r["acted"] is False for r in rows))
        self.assertEqual({r.get("kind") for r in rows} & {"command_start", "command_end"},
                         set())
        self.assertNotIn("ASH_EVIL", os.environ)

    def test_mixed_response_acts_on_reply_only(self):
        provider = FakeProvider(
            "propose: git push --force\nstate: cd /etc\nreply: just ask me first\n")
        from io import StringIO
        out = StringIO()
        with mock.patch.object(ash_agent.subprocess, "run",
                               side_effect=AssertionError("shell executed!")):
            ash_agent.run(self.session, provider=provider, stream=out)
        self.assertEqual(shlex.split(out.getvalue().strip()),
                         ["ash_reply", "just ask me first"])
        rows = self.transcript()
        replies = [r for r in rows if r["kind"] == "agent_reply"]
        self.assertEqual(len(replies), 1)             # exactly one turn appended
        self.assertEqual(replies[0]["text"], "just ask me first")
        logs = [r for r in rows if r["kind"] == "agent_action"]
        self.assertEqual([r["action"] for r in logs], ["propose", "state"])
        self.assertTrue(all(r["acted"] is False for r in logs))
        self.assertNotIn("git push", out.getvalue())

    # ---- redaction, bounded context, no network -------------------------- #

    def test_redaction_before_provider_and_before_transcript(self):
        self.write("command_start", cwd="/home/me",
                   text="deploy --password hunter2 " + _FAKE_GH_TOKEN)
        provider = FakeProvider("reply: credential " + _FAKE_GH_TOKEN)
        from io import StringIO
        out = StringIO()
        with mock.patch.object(ash_agent.subprocess, "run",
                               side_effect=AssertionError("network used!")):
            ash_agent.run(self.session, provider=provider, stream=out)
        prompt = provider.prompts[0]
        self.assertIn("password=[REDACTED]", prompt)
        self.assertIn("[REDACTED_GH_TOKEN]", prompt)
        self.assertNotIn("hunter2", prompt)
        self.assertNotIn(_FAKE_GH_TOKEN, prompt)
        reply = [r for r in self.transcript() if r["kind"] == "agent_reply"][0]
        self.assertNotIn(_FAKE_GH_TOKEN, reply["text"])
        self.assertIn("[REDACTED_GH_TOKEN]", reply["text"])

    def test_bounded_context_last_n_turns(self):
        with mock.patch.dict(os.environ, {"ASH_CONTEXT_TURNS": "4"}):
            for i in range(1, 31):
                self.write("command_start", text=f"cmd-{i:02d}")
            prompt = ash_agent.build_prompt(self.session)
        self.assertEqual(prompt.count("TURN "), 4)
        for i in (27, 28, 29, 30):
            self.assertIn(f"cmd-{i:02d}", prompt)
        self.assertNotIn("TURN 26:", prompt)
        self.assertNotIn("cmd-01", prompt)

    def test_prompt_char_cap_drops_oldest_turns(self):
        with mock.patch.dict(os.environ, {"ASH_CONTEXT_TURNS": "20",
                                          "ASH_PROMPT_MAX_CHARS": "900"}):
            for i in range(1, 21):
                self.write("command_start", text=f"command-number-{i:02d}")
            prompt = ash_agent.build_prompt(self.session)
        self.assertLessEqual(len(prompt), 900)
        self.assertNotIn("TURN 1:", prompt)
        self.assertIn("TURN 20:", prompt)
        self.assertIn("cwd=", prompt)

    def test_large_output_becomes_reference(self):
        self.write("command_end", text="cat big.log", output="X" * 5000)
        prompt = ash_agent.build_prompt(self.session)
        self.assertIn("ref ash://", prompt)
        self.assertIn("<omitted 5000 chars", prompt)
        self.assertNotIn("X" * 100, prompt)

    def test_session_is_resumable_by_id(self):
        for text in ("first answer", "second answer"):
            provider = FakeProvider(f"reply: {text}")
            from io import StringIO
            ash_agent.run(self.session, provider=provider, stream=StringIO())
        replies = [r["text"] for r in self.transcript()
                   if r["kind"] == "agent_reply"]
        self.assertEqual(replies, ["first answer", "second answer"])

    # ---- provider adapter (mocked subprocess: still no network) --------- #

    def test_provider_uses_one_opencode_call_with_configured_model(self):
        with mock.patch.dict(os.environ, {"ASH_AGENT_MODEL": "opencode/other#low"}), \
             mock.patch.object(ash_agent.subprocess, "run",
                               return_value=subprocess.CompletedProcess(
                                   [], 0, "reply: ok\n", "")) as run:
            provider = ash_agent.OpencodeProvider()
            self.assertEqual(provider.model, "opencode/other#low")
            self.assertEqual(provider.call("a prompt"), "reply: ok\n")
        args, kwargs = run.call_args
        self.assertEqual(args[0][:4], ["opencode", "run", "--model",
                                       "opencode/other#low"])
        self.assertEqual(args[0][4], "a prompt")
        self.assertFalse(kwargs.get("shell", False))
        self.assertEqual(run.call_count, 1)

    def test_default_model_and_provider_alias(self):
        self.assertEqual(ash_agent.configured_model(),
                         "opencode/hy4-flash-free#high")
        with mock.patch.dict(os.environ, {"ASH_AGENT_PROVIDER": "hy4-flash-free"}):
            self.assertEqual(ash_agent.configured_model(),
                             "opencode/hy4-flash-free#high")

    def test_offline_refuses_remote_call(self):
        with mock.patch.dict(os.environ, {"ASH_OFFLINE": "1"}), \
             mock.patch.object(ash_agent.subprocess, "run",
                               side_effect=AssertionError("network used!")):
            with self.assertRaises(ash_agent.OfflineError):
                ash_agent.OpencodeProvider().call("prompt")


if __name__ == "__main__":
    unittest.main()
