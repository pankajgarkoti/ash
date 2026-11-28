"""Build a query-class corpus from real voice transcripts (read-only).

Source: ~/.local/state/voice/transcripts/*.jsonl — each line is JSON with a
`text` field (a real dictated utterance, any language). Every utterance is a
human speaking naturally, so the natural label is `query` (it has no shell
shape; a shell would choke on it). All text passes through
redact.clean_and_redact before being written. Deduped; capped at 500 chars.

Usage:
  python3 src/ingest_voice.py --out data/voice_queries.jsonl
"""
import argparse
import glob
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from redact import clean_and_redact  # noqa: E402

DEFAULT_GLOB = str(Path.home() / ".local/state/voice/transcripts/*.jsonl")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--glob", default=DEFAULT_GLOB)
    ap.add_argument("--out", default="data/voice_queries.jsonl")
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()

    files = sorted(glob.glob(args.glob))
    if not files:
        print(f"no transcript files match {args.glob}", file=sys.stderr)
        return 1

    seen, out, skipped = set(), [], 0
    for path in files:
        session = os.path.basename(path)
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    d = json.loads(line)
                except json.JSONDecodeError:
                    skipped += 1
                    continue
                raw = d.get("text") or ""
                text = clean_and_redact(raw)
                if not text or len(text) > 500 or text in seen:
                    skipped += 1
                    continue
                lang = (d.get("lang") or "?").lower()
                # English-only router (owner, 28 Nov): non-English stays in the
                # corpus as out_of_scope, never trains and never counts as a miss.
                english = lang.startswith("en")
                label = "query" if english else "out_of_scope"
                seen.add(text)
                out.append({
                    "text": text,
                    "label": label,
                    "source": "voice",
                    "session": session,
                    "sigil": None,
                    "level_hint": "L1" if english else None,
                    "annotator": "ingest_voice",
                    "notes": f"lang={lang}" + ("" if english else "; english-only router"),
                })
                if args.limit and len(out) >= args.limit:
                    break
        if args.limit and len(out) >= args.limit:
            break

    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        for r in out:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"wrote {len(out)} redacted query lines "
          f"from {len(files)} transcript files -> {args.out} "
          f"(skipped {skipped} dup/empty/unparseable)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
