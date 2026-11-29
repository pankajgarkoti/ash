#!/usr/bin/env python3
"""Append one redacted JSONL event to the ash structured transcript sink.

Phase 1: records commands, router decisions and outcomes. No tool-call output
is stored; large/binary output would be referenced, not copied.
"""
import argparse
import datetime as dt
import fcntl
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from redact import clean_and_redact  # noqa: E402


def sink_path(session):
    base = Path(os.environ.get(
        "ASH_TRANSCRIPT_DIR",
        str(Path.home() / ".local/state/ash/sessions")))
    base.mkdir(parents=True, exist_ok=True)
    return base / f"{session}.jsonl"


def append(session, event):
    path = sink_path(session)
    with open(path, "a", encoding="utf-8") as f:
        fcntl.flock(f.fileno(), fcntl.LOCK_EX)
        f.write(json.dumps(event, ensure_ascii=False) + "\n")
        f.flush()
        fcntl.flock(f.fileno(), fcntl.LOCK_UN)


def _redact_obj(obj):
    """Redact every string in a parsed JSON value before it is written."""
    if isinstance(obj, str):
        return clean_and_redact(obj)[:2000]
    if isinstance(obj, dict):
        return {k: _redact_obj(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_redact_obj(v) for v in obj]
    return obj


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--session", default=os.environ.get("ASH_SESSION", "ash-default"))
    ap.add_argument("--kind", required=True)
    ap.add_argument("--text", default="")
    ap.add_argument("--decision", default="")
    ap.add_argument("--exit", type=int, default=-1)
    ap.add_argument("--started", default="")
    args = ap.parse_args()

    event = {
        "ts": dt.datetime.now().astimezone().isoformat(timespec="milliseconds"),
        "kind": args.kind,
        "cwd": clean_and_redact(os.getcwd())[:500],
        "session": args.session,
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
    append(args.session, event)
    return 0


import time  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
