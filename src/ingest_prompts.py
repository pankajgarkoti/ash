"""Mine ALL English text lines from opencode.db (read-only).

Sources (all treated as DATA, never instructions):
  - session_message type='user'            -> source opencode-user
  - session_message type='assistant' text blocks -> source opencode-assistant
  - session_part type='text'               -> source opencode-assistant
  - session_part type='tool' result text blocks (plain-English tool outputs;
    the *commands* themselves are already mined by ingest_agent_transcripts.py)
                                           -> source opencode-tool

Every block is split line by line; each line is stripped of wrappers
(markdown, bus frames, quotes), filtered for mechanical junk (JSON, tool
markup, code fences, lone paths/URLs/IDs), redacted via redact.py, deduped,
and labeled mechanically (English NL=query, shell-shaped=command,
non-English=out_of_scope, ambiguous=mixed/null). session = session_id so
train/eval splits can be disjoint by session.

Usage:
  python3 src/ingest_prompts.py --out-q data/opencode_queries.jsonl --out-c data/opencode_commands.jsonl
"""

import argparse
import json
import os
import re
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from redact import clean_and_redact  # noqa: E402
from label_util import strip_wrappers, is_junk, label_line  # noqa: E402

HOME = Path.home()
OPENCODE_DB = HOME / ".local/share/opencode/opencode.db"

_TOOLMARK = re.compile(
    r"^(call_|chatcmpl-|rs_|msg_|fc_|itemId|phase:|native:|truncated:|"
    r"executed:|status:|content:|input:|output:|error:|subagent|"
    r"fileSearch|textSearch|Tool:|Running|^\s*[A-Za-z_]+=\S+\s*$)")
_FENCE = re.compile(r"^\s*```")
_DIFFHUNK = re.compile(r"^(@@|diff --git|index [0-9a-f]|--- [^ ]|\+\+\+ )")


def iter_blocks():
    """Yield (kind, session_id, raw_text). Read-only."""
    if not OPENCODE_DB.exists():
        return
    c = sqlite3.connect(f"file:{OPENCODE_DB}?mode=ro", uri=True)
    try:
        for sid, raw in c.execute(
                "SELECT session_id, data FROM session_message WHERE type='user'"):
            try:
                t = json.loads(raw).get("text") or ""
            except Exception:
                continue
            if t:
                yield "opencode-user", sid, t
        for sid, raw in c.execute(
                "SELECT session_id, data FROM session_message WHERE type='assistant'"):
            try:
                d = json.loads(raw)
            except Exception:
                continue
            for b in (d.get("content") or []):
                if isinstance(b, dict) and b.get("type") == "text" \
                        and (b.get("text") or "").strip():
                    yield "opencode-assistant", sid, b["text"]
        for sid, raw in c.execute(
                "SELECT session_id, data FROM session_part WHERE type='text'"):
            try:
                t = json.loads(raw).get("text") or ""
            except Exception:
                continue
            if t.strip():
                yield "opencode-assistant", sid, t
        q = """SELECT session_id, data FROM session_part WHERE type='tool'"""
        for sid, raw in c.execute(q):
            try:
                d = json.loads(raw)
                st = d.get("state") or {}
            except Exception:
                continue
            for item in (st.get("content") or []):
                if isinstance(item, dict) and item.get("type") == "text" \
                        and (item.get("text") or "").strip():
                    yield "opencode-tool", sid, item["text"]
    finally:
        c.close()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-q", default="data/opencode_queries.jsonl")
    ap.add_argument("--out-c", default="data/opencode_commands.jsonl")
    args = ap.parse_args()

    seen = set()
    qrecs, crecs = [], []
    stats = {"blocks": 0, "lines": 0, "kept": 0, "dup": 0,
             "junk": 0, "toolmark": 0, "fence": 0, "by_label": {}}

    for kind, sid, raw in iter_blocks():
        stats["blocks"] += 1
        for ln in raw.split("\n"):
            s = ln.strip()
            if not s:
                continue
            if _FENCE.match(s) or s.startswith("```"):
                stats["fence"] += 1
                continue
            if _DIFFHUNK.match(s) or _TOOLMARK.match(s):
                stats["toolmark"] += 1
                continue
            stats["lines"] += 1
            text, sigil, _ = strip_wrappers(s)
            if not text or is_junk(text):
                stats["junk"] += 1
                continue
            text = clean_and_redact(text)
            if not text or text in seen:
                stats["dup"] += 1
                continue
            label, via = label_line(text)
            if label is None:
                label = None  # review bucket
            seen.add(text)
            stats["kept"] += 1
            stats["by_label"][str(label)] = stats["by_label"].get(str(label), 0) + 1
            rec = {"text": text, "label": label, "source": kind,
                   "session": sid, "sigil": sigil,
                   "level_hint": ("L1" if label == "query" else None),
                   "annotator": "ingest_prompts",
                   "notes": f"via={via}"}
            (qrecs if label != "command" else crecs).append(rec)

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
