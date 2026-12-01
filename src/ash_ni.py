#!/usr/bin/env python3
"""Non-interactive shell path for ash: command log and bounded output capture.

Interactive zsh already has ``preexec``/``precmd``. Plain SSH command form has
no PTY, so those hooks never fire. This module gives that path two stock,
explicit mechanisms:

* ``log`` writes a redacted ``ni_command`` event for a command observed by a
  non-interactive shell's DEBUG trap (bash ``BASH_ENV`` or zsh ``TRAPDEBUG``).
* ``run`` executes a command through ``ash-run``, records a normal
  ``command_start``/``command_end`` pair, and attaches bounded, redacted output
  to the end event.

Output is only attached when the pure policy would *allow* the command at the
current level. Destructive, outward and unconfirmed state-changing commands
are logged as text only, with ``output_omitted=unconfirmed-sensitive``. Nothing
here is ever executed by the agent; ``ash-run`` runs only what the user typed.
"""
import argparse
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
import ash_policy  # noqa: E402
import ash_sink  # noqa: E402
from redact import clean_and_redact  # noqa: E402

MAX_CAPTURE_CHARS = 4000        # hard cap before the prompt's per-field cap
MAX_TIMEOUT = 120               # never let an ash-run hang forever
TRUNCATION_MARK = "\n[ash: output truncated]"


@dataclass
class Captured:
    text: str
    exit_code: int
    included: bool
    risk: str
    decision: str
    truncated: bool


def output_verdict(command, level=None):
    """Pure policy verdict for output capture. Never executes ``command``.

    The trigger is "sigil": the user explicitly wrapped the line in ash-run,
    which is the non-interactive equivalent of typing ``?`` interactively.
    """
    try:
        return ash_policy.decide(command, level=level, trigger="sigil")
    except ValueError:
        return ash_policy.Decision("deny", "invalid level", "read-only",
                                   "L1", "sigil", 1, str(command))


def output_allowed(command, level=None):
    return output_verdict(command, level).decision == "allow"


def bound(text, limit=MAX_CAPTURE_CHARS):
    """Cap output before redaction so a long secret cannot expand or shrink it."""
    raw = text or ""
    if len(raw) <= limit:
        return raw, False
    room = max(0, limit - len(TRUNCATION_MARK))
    return raw[:room] + TRUNCATION_MARK, True


def capture(command, level=None, timeout=None, shell=None, cwd=None):
    """Run one command and return bounded, redacted, policy-checked output.

    stdout and stderr are combined; the captured bytes are bounded before
    redaction and never written to a transcript unless the policy allows it.
    """
    verdict = output_verdict(command, level)
    try:
        secs = float(timeout if timeout is not None
                     else os.environ.get("ASH_RUN_TIMEOUT", MAX_TIMEOUT))
    except (TypeError, ValueError):
        secs = MAX_TIMEOUT
    try:
        result = subprocess.run(
            command, shell=True, executable=shell or "/bin/sh",
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, errors="replace", timeout=secs, cwd=cwd, check=False)
        raw = result.stdout or ""
        code = result.returncode
    except (OSError, subprocess.TimeoutExpired) as exc:
        raw = f"ash-run: {exc}"
        code = 127
    limited, truncated = bound(raw)
    included = verdict.decision == "allow"
    text = clean_and_redact(limited) if included else ""
    return Captured(text=text, exit_code=code, included=included,
                    risk=verdict.risk, decision=verdict.decision,
                    truncated=truncated)


def append_ni_command(session, text, cwd=None):
    """Append one redacted, bounded DEBUG-trap command event."""
    event = ash_sink.build_event("ni_command", session, text or "", cwd=cwd)
    ash_sink.append(session, event)
    return event


def run(command, session, level=None, stream=None, cwd=None):
    """Execute a user-typed command, record it, and emit bounded output.

    The command itself comes from the user, not from the agent. The returned
    exit code is the command's own status so ``ash-run`` is a transparent
    wrapper in a shell chain.
    """
    stream = stream if stream is not None else sys.stdout
    start = ash_sink.build_event("command_start", session, command, cwd=cwd)
    ash_sink.append(session, start)
    got = capture(command, level=level, cwd=cwd)
    end = ash_sink.build_event(
        "command_end", session, command, exit_code=got.exit_code, cwd=cwd,
        output=got.text if got.included else None,
        output_omitted=None if got.included else "unconfirmed-sensitive",
        output_risk=got.risk, output_decision=got.decision,
        output_truncated=got.truncated)
    ash_sink.append(session, end)
    if got.text:
        stream.write(got.text)
        if not got.text.endswith("\n"):
            stream.write("\n")
    stream.flush()
    return got.exit_code


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="action", required=True)
    log = sub.add_parser("log", help="record one DEBUG-trap command")
    log.add_argument("--text", required=True)
    log.add_argument("--session", default=os.environ.get("ASH_SESSION", "ash-ni"))
    runp = sub.add_parser("run", help="record and execute one command")
    runp.add_argument("command")
    runp.add_argument("--session", default=os.environ.get("ASH_SESSION", "ash-ni"))
    runp.add_argument("--level", default=os.environ.get("ASH_LEVEL", "L1"))
    args = ap.parse_args(argv)
    if args.action == "log":
        append_ni_command(args.session, args.text)
        return 0
    return run(args.command, args.session, level=args.level)


if __name__ == "__main__":
    raise SystemExit(main())
