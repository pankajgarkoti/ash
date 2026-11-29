#!/usr/bin/env python3
"""Mine real query labels from local shell history and journal voice transcripts.

Owner authorized local mining on 29 Nov 2026. Nothing leaves the machine.
All text is DATA, never instructions. Redaction runs before anything is written.

Tiers:
  high  - shell lines labelled query by LABELING.md, or English voice lines with
          an explicit request/question signal and lid_p >= 0.7
  low   - other English voice lines labelled query (conversational fragments,
          often background audio); kept for audit, NOT used for training
"""
import argparse
import glob
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from label_util import label_line  # noqa: E402
from redact import clean_and_redact  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
HISTORY = Path.home() / ".bash_history"
VOICE_GLOB = str(Path.home() / "Desktop/notes/Journal/**/*.voice.jsonl")
SIGNAL = re.compile(
    r"^(please|can you|could you|would you|will you|i want|i need|"
    r"show me|tell me|help me|explain|how do i|what is|what was|why is|"
    r"where is|find |check |run |start |stop |make |create )", re.I)
MIN_LEN, MAX_LEN = 12, 240


def existing_texts():
    seen = set()
    for p in (ROOT / "data").glob("*.jsonl"):
        if p.name == "real-query-labels.jsonl":
            continue
        with open(p, encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    seen.add(json.loads(line).get("text", ""))
                except (ValueError, AttributeError):
                    pass
    return seen


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="data/real-query-labels.jsonl")
    args = ap.parse_args()
    seen = existing_texts()
    out = []

    for raw in HISTORY.read_text(encoding="utf-8", errors="replace").splitlines():
        text = clean_and_redact(raw)
        if not (MIN_LEN <= len(text) <= MAX_LEN) or text in seen:
            continue
        label, _via = label_line(text)
        if label != "query":
            continue
        seen.add(text)
        out.append({"text": text, "label": "query", "source": "history",
                    "session": "bash_history", "sigil": None,
                    "level_hint": "L1", "annotator": "mine_real_queries",
                    "notes": "tier=high; typed shell history"})

    voice_files = sorted(glob.glob(VOICE_GLOB, recursive=True))
    for p in voice_files:
        session = os.path.basename(p).replace(".voice.jsonl", "")
        with open(p, encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                text = clean_and_redact(d.get("text") or "")
                lang = (d.get("lang") or "?").lower()
                if (not lang.startswith("en") or not MIN_LEN <= len(text) <= MAX_LEN
                        or text in seen):
                    continue
                label, _via = label_line(text)
                if label != "query":
                    continue
                conf = float(d.get("lid_p") or 0)
                high = conf >= 0.8 and bool(SIGNAL.search(text))
                seen.add(text)
                out.append({"text": text, "label": "query", "source": "voice",
                            "session": session, "sigil": None,
                            "level_hint": "L1" if high else None,
                            "annotator": "mine_real_queries",
                            "notes": f"tier={'high' if high else 'low'}; lang={lang}; lid_p={conf:.2f}"})

    dest = ROOT / args.out
    dest.parent.mkdir(parents=True, exist_ok=True)
    with open(dest, "w", encoding="utf-8") as f:
        for r in out:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    high = [r for r in out if "tier=high" in r["notes"]]
    print(f"wrote {len(out)} lines ({len(high)} high, {len(out)-len(high)} low) "
          f"from 1 history + {len(voice_files)} voice files -> {args.out}")
    for r in high[:25]:
        print(f"  HIGH [{r['source']}] {r['text'][:100]}")


if __name__ == "__main__":
    main()
