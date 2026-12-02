#!/usr/bin/env python3
"""Shell-side agent entry point for ash.

Explicit and opt-in. It never touches the live shell state and never executes a
proposal itself. The zsh layer calls ``ash-ask <text>`` when the owner has
enabled the agent path; the line is appended to the transcript, the bounded
agent loop runs, and tagged events are printed for the terminal. ``ask()``
passes ``ASH_TURNS`` (or an explicit ``turns`` argument) to the loop, so the
fork bridge needs no change to select multiple turns.
"""
import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
import ash_agent  # noqa: E402
import ash_config  # noqa: E402
from ash_sink import clean_and_redact  # noqa: E402


def should_invoke(line, decision=None, level=None):
    """Pure decision helper. Returns (bool, trigger)."""
    lvl = (level or os.environ.get("ASH_LEVEL", "L1")).upper()
    if lvl == "L0":
        return False, "off"
    text = (line or "").strip()
    if text.startswith("?"):
        return True, "sigil"
    if lvl not in ("L1", "L2", "L3"):
        return False, "unknown-level"
    if not decision:
        return False, "no-decision"
    try:
        d = json.loads(decision) if isinstance(decision, str) else decision
    except ValueError:
        return False, "bad-decision"
    if d.get("label") != "query":
        return False, "command"
    conf = float(d.get("confidence") or 0)
    if conf < 0.5:
        return False, "low-confidence"
    return True, "nl"


def resolve_provider(provider=None):
    """Pick the provider for one shell-path turn.

    The official ``opencode`` provider (direct HTTPS with the stored
    credential) is the default, so an injected CLI wrapper (the fork bridge's
    BoundedProvider) is replaced by it unless the configuration selects the
    CLI explicitly (``ash_provider "cli"`` or ASH_PROVIDER_MODE=cli), or no
    stored credential exists, or the injected provider is a test double marked
    ``test_provider`` (FakeProvider in smoke fixtures).
    """
    if provider is None:
        return ash_agent.make_provider()
    if getattr(provider, "test_provider", False):
        return provider
    if ash_config.provider_name() == ash_config.PROVIDER_CLI:
        return provider
    try:
        return ash_agent.DirectProvider()
    except ash_agent.AuthUnavailable:
        return provider


def ask(line, session, decision=None, level=None, provider=None, stream=None,
        turns=None):
    """Append the user turn, run the bounded agent loop, return its outputs.

    ``turns`` is the explicit pass-through from a caller such as the zsh fork
    bridge. When it is omitted, ASH_TURNS (default 1) is resolved here so the
    bridge's existing ``shell.ask(...)`` call picks up multi-turn without any
    change to the fork or its C builtin. One provider call happens per turn and
    the loop self-stops on ``done`` or at the hard bound.
    """
    text = clean_and_redact(line)[:2000]
    invoke, trigger = should_invoke(line, decision, level)
    if not invoke:
        return []
    bound = ash_agent.resolve_turns(turns)
    # The query marker opens this invocation's transcript window. It is
    # written with a timestamp to both stores so build_prompt can window the
    # prompt to exactly this ask; earlier tasks stay on disk for audit.
    ash_agent.append_audit(session, "agent_query", text=text,
                           trigger=trigger, turns=bound)
    return ash_agent.run(session, provider=resolve_provider(provider),
                         stream=stream, level=level, trigger=trigger,
                         turns=bound)


class FakeProvider:
    """For tests only: one fixed reply, no network."""
    test_provider = True       # resolve_provider must never replace a fake

    def __init__(self, reply="reply: test reply"):
        self.reply = reply
    def call(self, prompt):
        return self.reply



def main(argv=None):
    ap = argparse.ArgumentParser(description="ash explicit agent entry point")
    ap.add_argument("--line", required=True, help="accepted query line")
    ap.add_argument("--session", default=os.environ.get("ASH_SESSION", "ash-default"))
    ap.add_argument("--decision", default="", help="router decision JSON, optional")
    ap.add_argument("--level", default=None)
    ap.add_argument("--turns", type=int, default=None,
                    help="loop bound, overrides ASH_TURNS (default 1)")
    ap.add_argument("--fake-reply", default=None, help="tests only: fixed reply")
    args = ap.parse_args(argv)
    # ASH_FAKE_REPLY is a test hook (used by shim tests over plain SSH); the
    # shim still checks the opt-in gate before it ever reaches this process.
    fake = args.fake_reply or os.environ.get("ASH_FAKE_REPLY") or None
    if os.environ.get("ASH_AGENT_ENABLED", "").lower() not in ("1", "true", "yes") \
            and not fake:
        print("ash agent path is disabled; set ASH_AGENT_ENABLED=1", file=sys.stderr)
        return 2
    provider = FakeProvider(fake) if fake else None
    ask(args.line, args.session, decision=args.decision, level=args.level,
        provider=provider, turns=args.turns)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
