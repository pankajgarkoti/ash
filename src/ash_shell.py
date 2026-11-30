#!/usr/bin/env python3
"""Shell-side agent entry point for ash.

Explicit and opt-in. It never touches the live shell state and never executes a
proposal. The zsh layer calls ``ash-ask <text>`` when the owner has enabled the
agent path; the line is appended to the transcript, one agent turn runs, and
tagged events are printed for the terminal.
"""
import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
import ash_agent  # noqa: E402
from ash_sink import append, clean_and_redact  # noqa: E402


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


def ask(line, session, decision=None, level=None, provider=None, stream=None):
    """Append the user turn, run one agent turn, return its outputs."""
    text = clean_and_redact(line)[:2000]
    invoke, trigger = should_invoke(line, decision, level)
    if not invoke:
        return []
    append(session, {"kind": "agent_query", "text": text, "trigger": trigger})
    return ash_agent.run(session, provider=provider, stream=stream,
                         level=level, trigger=trigger)


class FakeProvider:
    """For tests only: one fixed reply, no network."""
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
        provider=provider)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
