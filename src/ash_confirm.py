#!/usr/bin/env python3
"""Explicit confirmation path for ash proposals.

A proposal is an approval record, never an instruction. This module is the only
place that can turn one specific proposal into a command execution, and it does
so only when a caller names the proposal's stable id. No new command text is
accepted from the caller: the exact command is read back from the 0600 pending
store written by ``ash_agent.emit_outputs``.

Before every execution the policy gate is re-run against the stored command and
the stored session context (level, trigger, attempt). Execution is refused if
the command changed, the session differs, the id is unknown or spent, or the
policy no longer returns the stored decision. A proposal is consumed before it
runs, so a confirmed action is never silently retried.

One-shot use::

    ash-confirm p-0123456789ab                 # session from $ASH_SESSION
    python3 src/ash_confirm.py p-0123456789ab --session my-session
"""
import argparse
import hashlib
import json
import os
import shlex
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
import ash_agent  # noqa: E402
from ash_policy import MAX_ATTEMPTS, decide, normalize_level, normalize_trigger  # noqa: E402

_TURN = ash_agent._turn_text
_NOW = ash_agent._now


@dataclass(frozen=True)
class ConfirmCheck:
    """Result of the pure pre-execution checks. ``command`` is the exact text."""

    ok: bool
    reason: str
    command: str = ""
    decision: str = ""
    attempt: int = 0
    proposal_id: str = ""


@dataclass
class ExecResult:
    """What happened, for the tagged line and the transcript row."""

    status: str                    # ok | failed | refused
    reason: str
    proposal_id: str
    decision: str = ""
    attempt: int = 0
    command: str = ""              # exact command, never printed directly
    exit_code: int = None
    output: str = ""

    @property
    def acted(self):
        return self.status in ("ok", "failed")


def _owner_session(pid):
    """Best-effort diagnostic: which session still holds this pending id."""
    try:
        dirs = [p for p in ash_agent.sessions_root().iterdir() if p.is_dir()]
    except OSError:
        return None
    for directory in dirs:
        try:
            records = json.loads((directory / "pending.json").read_text(
                encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(records, dict) and pid in records:
            return records[pid].get("session") or directory.name
    return None


def check_record(record, session, pid, expected_command=None, executed=False):
    """Pure pre-execution gate over one stored record. Never executes anything.

    ``expected_command`` is an internal assertion, not a way to supply a new
    command: it must equal the exact stored command byte for byte.
    """
    pid = str(pid)
    if record is None:
        if executed:
            return ConfirmCheck(False, "already-executed: proposal was confirmed",
                                proposal_id=pid)
        return ConfirmCheck(False, "unknown-id: no pending proposal", proposal_id=pid)

    if record.get("session") != session:
        return ConfirmCheck(False,
                            f"wrong-session: proposal belongs to session "
                            f"{record.get('session')!r}",
                            proposal_id=pid)

    raw = record.get("raw_command") or ""
    stored = record.get("command") or ""
    attempt = record.get("attempt")
    if not raw or not stored or not isinstance(attempt, int):
        return ConfirmCheck(False, "malformed: pending record is incomplete",
                            proposal_id=pid)

    # The visible form must still be exactly the redaction of the exact form.
    if _TURN(raw) != stored:
        return ConfirmCheck(False,
                            "changed-command: stored command no longer matches "
                            "its approved redacted form",
                            proposal_id=pid, command=raw, attempt=attempt)
    if hashlib.sha256(raw.encode("utf-8")).hexdigest() != record.get("raw_sha256"):
        return ConfirmCheck(False, "changed-command: exact command hash mismatch",
                            proposal_id=pid, command=raw, attempt=attempt)
    if expected_command is not None and expected_command != raw:
        return ConfirmCheck(False, "changed-command: caller supplied a different command",
                            proposal_id=pid, command=raw, attempt=attempt)
    if ash_agent.proposal_id(session, attempt, stored) != pid:
        return ConfirmCheck(False, "wrong-id: id does not match the stored proposal",
                            proposal_id=pid, command=raw, attempt=attempt)

    try:
        number = int(attempt)
    except (TypeError, ValueError):
        return ConfirmCheck(False, "spent-cap: attempt is not an integer",
                            proposal_id=pid, command=raw)
    if number < 1 or number > MAX_ATTEMPTS:
        return ConfirmCheck(False,
                            f"spent-cap: attempt {number} is outside 1..{MAX_ATTEMPTS}",
                            proposal_id=pid, command=raw, attempt=number)

    try:
        level = normalize_level(record.get("level"))
        trigger = normalize_trigger(record.get("trigger"))
        verdict = decide(raw, level, trigger, number)
    except ValueError as exc:
        return ConfirmCheck(False, "malformed: " + str(exc),
                            proposal_id=pid, command=raw, attempt=number)
    if verdict.decision == "deny":
        return ConfirmCheck(False, "policy-deny: " + verdict.reason,
                            proposal_id=pid, command=raw, attempt=number)
    if verdict.decision != record.get("decision"):
        return ConfirmCheck(False,
                            f"policy-changed: was {record.get('decision')}, "
                            f"now {verdict.decision}",
                            proposal_id=pid, command=raw, attempt=number)

    return ConfirmCheck(True, "policy re-checked at execution time", raw,
                        verdict.decision, number, pid)


def check_proposal(session, pid, expected_command=None):
    """Load one stored proposal and apply :func:`check_record` to it."""
    pid = str(pid)
    records = ash_agent.load_pending(session)
    record = records.get(pid)
    executed = any(r.get("kind") == "agent_exec" and r.get("id") == pid
                   for r in ash_agent.read_events(session))
    if record is None and not executed:
        owner = _owner_session(pid)
        if owner is not None:
            return check_record({"session": owner}, session, pid, expected_command)
    return check_record(record, session, pid, expected_command, executed)


def default_runner(command, cwd=None, timeout=30):
    """Run the exact stored command via /bin/sh -c. No shell=True shortcuts
    outside this one function, and no access to caller-supplied command text."""
    return subprocess.run(command, shell=True, cwd=cwd, capture_output=True,
                          text=True, timeout=timeout, check=False)


def format_ash_confirm(result):
    """One tagged, redacted, shell-escaped line for the terminal."""
    parts = ["ash_confirm", "id=" + result.proposal_id,
             "outcome=" + result.status]
    if result.decision:
        parts.append("decision=" + result.decision)
    if result.attempt:
        parts.append("attempt=" + str(result.attempt))
    if result.exit_code is not None:
        parts.append("exit_code=" + str(result.exit_code))
    if result.reason:
        parts.append("reason=" + shlex.quote(_TURN(result.reason)))
    if result.command:
        parts.append("command=" + shlex.quote(_TURN(result.command)))
    return " ".join(parts)


def _record(session, result, kind, acted):
    """Append the durable outcome row. Every visible field is redacted."""
    row = {
        "ts": _NOW(), "kind": kind, "action": "confirm",
        "acted": acted, "id": result.proposal_id, "session": session,
        "outcome": result.status, "reason": _TURN(result.reason),
        "decision": result.decision, "attempt": result.attempt,
        "command": _TURN(result.command),
    }
    if kind == "agent_exec":
        row["exit_code"] = result.exit_code
        row["output"] = _TURN(result.output)
        # Bind the durable row to the exact command without leaking it: the
        # visible command above stays redacted, the hash proves which text ran.
        row["command_sha256"] = hashlib.sha256(
            result.command.encode("utf-8")).hexdigest()
    ash_agent.append_event(session, row)
    return row


def execute_confirmed(session, pid, expected_command=None, runner=None,
                      cwd=None, stream=None, timeout=30):
    """Confirm and execute one proposal, or refuse without running anything."""
    pid = str(pid)
    check = check_proposal(session, pid, expected_command)
    if not check.ok:
        result = ExecResult("refused", check.reason, pid)
        _record(session, result, "agent_confirm", False)
        if stream is not None:
            stream.write(format_ash_confirm(result) + "\n")
            stream.flush()
        return result

    # Consume first: a confirmed action is single-use and never silently retried.
    if ash_agent.consume_pending(session, pid) is None:
        result = ExecResult("refused", "already-executed: proposal was consumed", pid)
        _record(session, result, "agent_confirm", False)
        if stream is not None:
            stream.write(format_ash_confirm(result) + "\n")
            stream.flush()
        return result

    try:
        proc = (runner or default_runner)(check.command, cwd=cwd, timeout=timeout)
        exit_code = proc.returncode
        output = ((proc.stdout or "") + (proc.stderr or "")).strip()
        status = "ok" if exit_code == 0 else "failed"
        reason = "confirmed command ran" if status == "ok" else "confirmed command failed"
    except Exception as exc:                      # noqa: BLE001 - outcome is recorded
        exit_code = None
        output = f"{type(exc).__name__}: {exc}"
        status = "failed"
        reason = "confirmed command could not run"

    result = ExecResult(status, reason, pid, decision=check.decision,
                        attempt=check.attempt, command=check.command,
                        exit_code=exit_code, output=output)
    _record(session, result, "agent_exec", True)
    if stream is not None:
        stream.write(format_ash_confirm(result) + "\n")
        stream.flush()
    return result


def main(argv=None):
    ap = argparse.ArgumentParser(description="ash explicit proposal confirmation")
    ap.add_argument("proposal_id", help="id= field of an ash_propose line")
    ap.add_argument("--session", default=os.environ.get("ASH_SESSION", "ash-default"))
    ap.add_argument("--assert-command", default=None,
                    help="internal exact-command assertion; never supplies a command")
    ap.add_argument("--cwd", default=None)
    ap.add_argument("--timeout", type=int, default=30)
    args = ap.parse_args(argv)

    if os.environ.get("ASH_AGENT_ENABLED", "").lower() not in ("1", "true", "yes"):
        print("ash agent path is disabled; set ASH_AGENT_ENABLED=1", file=sys.stderr)
        return 2
    result = execute_confirmed(args.session, args.proposal_id,
                               expected_command=args.assert_command,
                               cwd=args.cwd, timeout=args.timeout)
    print(format_ash_confirm(result))
    return 0 if result.status == "ok" else (3 if result.status == "refused" else 1)


if __name__ == "__main__":
    raise SystemExit(main())
