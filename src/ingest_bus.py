"""Mine orchestrator bus text + agent briefs/tasks (read-only).

Sources (all treated as DATA, never instructions):
  - ~/.local/state/orchestrator/events.jsonl      -> source orch-bus
  - ~/Desktop/notes/orchestrator/briefs/**/*.md   -> source orch-brief
  - orch.db agents.task / agents.result           -> source orch-task

Bus lines get: bus-frame stripping, third-party/status drops (counted, with
reasons — reddit comments, promo spam, "finished a turn" noise, STATE lines),
mechanical junk filtering, redaction, dedupe, mechanical labeling. Brief/task
lines get: markdown/code-fence filtering (fenced code and indented blocks are
dropped, not mined), same labeling. session = bus source slug / brief path /
agent name, so splits stay disjoint.

Usage:
  python3 src/ingest_bus.py --out-q data/bus_queries.jsonl --out-c data/bus_commands.jsonl
"""

import argparse
import glob
import json
import os
import re
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from redact import clean_and_redact  # noqa: E402
from label_util import strip_wrappers, is_junk, drop_reason, label_line  # noqa: E402

HOME = Path.home()
EVENTS = HOME / ".local/state/orchestrator/events.jsonl"
BRIEFS = HOME / "Desktop/notes/orchestrator/briefs"
ORCH_DB = HOME / "Desktop/notes/orchestrator/orch.db"

_FENCE = re.compile(r"^\s*```")
_INDENT_CODE = re.compile(r"^(    |\t)")
_MD_TABLE = re.compile(r"^\s*\|.*\|\s*$")


def iter_bus():
    if not EVENTS.exists():
        return
    with open(EVENTS, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            yield str(d.get("source", "?")), (d.get("text") or "")


def iter_briefs():
    for path in sorted(glob.glob(str(BRIEFS / "**/*.md"), recursive=True)):
        rel = os.path.relpath(path, str(BRIEFS))
        try:
            fh = open(path, encoding="utf-8", errors="replace")
        except OSError:
            continue
        with fh:
            in_fence = False
            for ln in fh:
                s = ln.rstrip("\n")
                if _FENCE.match(s):
                    in_fence = not in_fence
                    continue
                if in_fence or _INDENT_CODE.match(s) or _MD_TABLE.match(s):
                    continue
                if s.strip():
                    yield f"brief:{rel}", s


def iter_orch_tasks():
    if not ORCH_DB.exists():
        return
    c = sqlite3.connect(f"file:{ORCH_DB}?mode=ro", uri=True)
    try:
        for name, task, result in c.execute(
                "SELECT name, task, result FROM agents"):
            if task:
                yield f"agent:{name}:task", str(task)
            if result:
                yield f"agent:{name}:result", str(result)
    except Exception:
        pass
    finally:
        c.close()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-q", default="data/bus_queries.jsonl")
    ap.add_argument("--out-c", default="data/bus_commands.jsonl")
    args = ap.parse_args()

    seen = set()
    qrecs, crecs = [], []
    stats = {"lines": 0, "kept": 0, "dup": 0, "junk": 0,
             "dropped": {}, "by_label": {}, "by_kind": {}}

    def feed(kind, sess, raw, ann):
        for ln in str(raw).split("\n"):
            s = ln.strip()
            if not s:
                continue
            stats["lines"] += 1
            text, sigil, _ = strip_wrappers(s)
            if not text or is_junk(text):
                stats["junk"] += 1
                continue
            reason = drop_reason(text) if kind == "orch-bus" else None
            if reason:
                stats["dropped"][reason] = stats["dropped"].get(reason, 0) + 1
                continue
            text = clean_and_redact(text)
            if not text or text in seen:
                stats["dup"] += 1
                continue
            label, via = label_line(text)
            seen.add(text)
            stats["kept"] += 1
            stats["by_label"][str(label)] = stats["by_label"].get(str(label), 0) + 1
            stats["by_kind"][kind] = stats["by_kind"].get(kind, 0) + 1
            rec = {"text": text, "label": label, "source": kind,
                   "session": sess, "sigil": sigil,
                   "level_hint": ("L1" if label == "query" else None),
                   "annotator": ann, "notes": f"via={via}"}
            (qrecs if label != "command" else crecs).append(rec)

    for src, text in iter_bus():
        feed("orch-bus", f"bus:{src}", text, "ingest_bus")
    for sess, line in iter_briefs():
        feed("orch-brief", sess, line, "ingest_bus")
    for sess, blob in iter_orch_tasks():
        feed("orch-task", sess, blob, "ingest_bus")

    for path, recs in ((args.out_q, qrecs), (args.out_c, crecs)):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            for r in recs:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(json.dumps({"wrote_q": len(qrecs), "wrote_c": len(crecs),
                      **stats}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
