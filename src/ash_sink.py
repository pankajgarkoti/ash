#!/usr/bin/env python3
"""Append one redacted JSONL event to the ash structured transcript sink.

Phase 1 records commands, router decisions and outcomes. ``ash-run`` may append
bounded, redacted output to a command_end event; the agent prompt caps each
field again. Large output is referenced, not copied, on the prompt side.

Interactive programs are opaque: a detected TUI contributes only
``interactive_start`` / ``interactive_end`` events (cwd, timestamps, program
name). No terminal bytes are read, captured or stored. Commands accepted while
another program is opaque are marked ``nested`` so they are not mistaken for
ordinary top-level output.
"""
import argparse
import datetime as dt
import fcntl
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from redact import clean_and_redact  # noqa: E402
from ash_interactive import (  # noqa: E402
    INTERACTIVE_END, INTERACTIVE_START, InteractiveProgram,
    command_fingerprint, detect_interactive, end_event, load_registry,
    save_registry, start_event,
)


def sink_path(session):
    base = Path(os.environ.get(
        "ASH_TRANSCRIPT_DIR",
        str(Path.home() / ".local/state/ash/sessions")))
    base.mkdir(parents=True, exist_ok=True)
    return base / f"{session}.jsonl"


# The non-interactive DEBUG-trap log is bounded: commands are cheap, but an
# unattended shell can still generate thousands of them in a long session.
MAX_LOG_LINES = 300
KEEP_LOG_LINES = 200
MAX_SINK_OUTPUT_CHARS = 4000


def _prune(path):
    """Keep the most recent lines when an automatic command log grows large."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    if len(lines) <= MAX_LOG_LINES:
        return
    with open(path, "w", encoding="utf-8") as f:
        fcntl.flock(f.fileno(), fcntl.LOCK_EX)
        f.write("\n".join(lines[-KEEP_LOG_LINES:]) + "\n")
        f.flush()
        fcntl.flock(f.fileno(), fcntl.LOCK_UN)


def append(session, event):
    path = sink_path(session)
    with open(path, "a", encoding="utf-8") as f:
        fcntl.flock(f.fileno(), fcntl.LOCK_EX)
        f.write(json.dumps(event, ensure_ascii=False) + "\n")
        f.flush()
        fcntl.flock(f.fileno(), fcntl.LOCK_UN)
    if event.get("kind") == "ni_command":
        _prune(path)


def _redact_obj(obj):
    """Redact every string in a parsed JSON value before it is written."""
    if isinstance(obj, str):
        return clean_and_redact(obj)[:2000]
    if isinstance(obj, dict):
        return {k: _redact_obj(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_redact_obj(v) for v in obj]
    return obj


def build_event(kind, session, text="", decision="", exit_code=-1,
                started="", cwd=None, now=None, output=None,
                output_omitted=None, output_risk=None, output_decision=None,
                output_truncated=False):
    """Build one redacted event, same path as the CLI.

    ``now`` and ``cwd`` are injectable so an offline harness can replay the
    sink with fixed timestamps and no dependence on the caller's directory.
    ``output`` is redacted and capped here, so no caller can smuggle raw bytes
    into a transcript through a field the agent later reads.
    """
    if now is None:
        now = dt.datetime.now().astimezone()
    if cwd is None:
        cwd = os.getcwd()
    event = {
        "ts": now.isoformat(timespec="milliseconds"),
        "kind": kind,
        "cwd": clean_and_redact(str(cwd))[:500],
        "session": session,
        "text": clean_and_redact(text)[:2000],
    }
    if decision:
        try:
            event["router"] = _redact_obj(json.loads(decision))
        except ValueError:
            event["router_raw"] = clean_and_redact(decision)[:500]
    if output is not None and output != "":
        event["output"] = clean_and_redact(str(output))[:MAX_SINK_OUTPUT_CHARS]
    if output_omitted:
        event["output_omitted"] = clean_and_redact(str(output_omitted))[:64]
    if output_risk:
        event["output_risk"] = clean_and_redact(str(output_risk))[:32]
    if output_decision:
        event["output_decision"] = clean_and_redact(str(output_decision))[:32]
    if output_truncated:
        event["output_truncated"] = True
    if kind == "command_end":
        event["exit_code"] = exit_code
        if started:
            try:
                event["duration_ms"] = int(time.time() * 1000) - int(started)
            except ValueError:
                pass
    return event


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--session", default=os.environ.get("ASH_SESSION", "ash-default"))
    ap.add_argument("--kind", required=True)
    ap.add_argument("--text", default="")
    ap.add_argument("--decision", default="")
    ap.add_argument("--exit", type=int, default=-1)
    ap.add_argument("--started", default="")
    ap.add_argument("--program", default="")
    args = ap.parse_args()

    session = args.session
    cwd = clean_and_redact(os.getcwd())[:500]
    event = {
        "ts": dt.datetime.now().astimezone().isoformat(timespec="milliseconds"),
        "kind": args.kind,
        "cwd": cwd,
        "session": session,
        "text": clean_and_redact(args.text)[:2000],
    }
    if args.decision:
        try:
            event["router"] = _redact_obj(json.loads(args.decision))
        except ValueError:
            event["router_raw"] = clean_and_redact(args.decision)[:500]
    if args.kind == "command_end":
        event["exit_code"] = args.exit
        if args.started:
            try:
                event["duration_ms"] = int(time.time() * 1000) - int(args.started)
            except ValueError:
                pass

    # Interactive events are generated by the detector, never from --text.
    # A direct call may supply --program only; nothing else can carry bytes.
    if args.kind in (INTERACTIVE_START, INTERACTIVE_END):
        program = InteractiveProgram(clean_and_redact(args.program)[:64] or "program",
                                     "unknown")
        if args.kind == INTERACTIVE_START:
            append(session, start_event(program, cwd, session))
        else:
            append(session, end_event(program, cwd, session))
        return 0

    registry = load_registry(session)

    if args.kind == "command_start":
        program = detect_interactive(args.text)
        fingerprint = command_fingerprint(args.text)
        if program is not None:
            nested = registry.is_opaque
            registry.begin(fingerprint, program.name, cwd, event["ts"],
                           command_hash=fingerprint, nested=nested,
                           program_kind=program.kind)
            save_registry(session, registry)
            append(session, start_event(program, cwd, session,
                                        started=event["ts"], nested=nested))
            return 0
        if registry.is_opaque:
            event["nested"] = True
            event["opaque_program"] = registry.peek().program
        append(session, event)
        return 0

    if args.kind == "command_end":
        fingerprint = command_fingerprint(args.text)
        entry = registry.finish(fingerprint)
        if entry is not None:
            save_registry(session, registry)
            program = InteractiveProgram(entry.program, entry.program_kind)
            append(session, end_event(program, cwd, session,
                                      started=entry.started,
                                      nested=entry.nested))
            return 0
        if registry.is_opaque:
            event["nested"] = True
            event["opaque_program"] = registry.peek().program
        append(session, event)
        return 0

    append(session, event)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
