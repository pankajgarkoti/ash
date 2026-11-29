#!/usr/bin/env python3
"""Mine genuine agent-input lines from opencode.db (read-only).

Owner decision 29 Nov 2026: every line the owner types into an agent prompt is a
`query` by definition — even if it happens to look like a shell command. The old
`opencode_queries.jsonl` mechanically relabeled lines by shape and was retired;
this script labels by SOURCE instead, which is the actual ground truth.

Nothing leaves the machine. Redaction runs before anything is written.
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

ROOT = Path(__file__).resolve().parent.parent
OPENCODE_DB = Path.home() / ".local/share/opencode/opencode.db"
NON_LATIN = re.compile(r"[\u0400-\u04FF\u0600-\u06FF\u0900-\u097F"
                       r"\u4E00-\u9FFF\uAC00-\uD7AF]")
MIN_LEN, MAX_LEN = 2, 500


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="data/opencode-user-prompts.jsonl")
    args = ap.parse_args()
    if not OPENCODE_DB.exists():
        print(f"no database at {OPENCODE_DB}", file=sys.stderr)
        return 1

    con = sqlite3.connect(f"file:{OPENCODE_DB}?mode=ro", uri=True)
    seen, out, counts = set(), [], {}
    for sid, raw in con.execute(
            "SELECT session_id, data FROM session_message WHERE type='user'"):
        try:
            text = json.loads(raw).get("text") or ""
        except (ValueError, AttributeError):
            continue
        for line in text.splitlines():
            clean = clean_and_redact(line)
            if not (MIN_LEN <= len(clean) <= MAX_LEN) or clean in seen:
                continue
            seen.add(clean)
            label = "out_of_scope" if NON_LATIN.search(clean) else "query"
            counts[label] = counts.get(label, 0) + 1
            out.append({
                "text": clean,
                "label": label,
                "source": "opencode-user",
                "session": sid,
                "sigil": None,
                "level_hint": "L1" if label == "query" else None,
                "annotator": "owner-input-by-definition",
                "notes": "user-role message; source-based label (not shell shape)",
            })
    con.close()

    dest = ROOT / args.out
    dest.parent.mkdir(parents=True, exist_ok=True)
    with open(dest, "w", encoding="utf-8") as f:
        for r in out:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"wrote {len(out)} lines {counts} -> {args.out}")
    for r in out[:12]:
        print(f"  [{r['label']}] {r['text'][:100]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
