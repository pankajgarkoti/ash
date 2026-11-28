"""Read-only inventory + redacted sampling of local shell history.

Never executes anything. Reads ~/.bash_history, $HISTFILE, ~/.zsh_history
(including zsh extended `: ts:dur;cmd` format). Writes only redacted text
with label=null for later human labeling per LABELING.md.

Usage:
  python3 src/ingest.py --inventory
  python3 src/ingest.py --sample 200 [--out data/samples_unlabeled.jsonl]
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from redact import clean_and_redact  # noqa: E402

CANDIDATES = [
    os.environ.get("HISTFILE") or "",
    os.path.expanduser("~/.bash_history"),
    os.path.expanduser("~/.zsh_history"),
    os.path.expanduser("~/.histfile"),
]


def read_history_file(path: str) -> list:
    """Return raw command strings; handles zsh extended-history lines."""
    cmds = []
    with open(path, encoding="utf-8", errors="replace") as f:
        buf = ""
        for raw in f:
            line = raw.rstrip("\n")
            if line.startswith(": ") and ";" in line:
                # zsh extended: ": 1690000000:0;actual command" (may be multiline)
                _, _, cmd = line.partition(";")
                if buf:
                    cmds.append(buf)
                buf = cmd
            elif line.endswith("\\"):
                buf += line[:-1] + "\n" if buf else line[:-1] + "\n"
            else:
                if buf:
                    cmds.append(buf + line)
                    buf = ""
                else:
                    cmds.append(line)
        if buf:
            cmds.append(buf)
    return cmds


def inventory() -> dict:
    inv = {}
    for p in dict.fromkeys([c for c in CANDIDATES if c]):
        if os.path.isfile(p):
            try:
                cmds = read_history_file(p)
                inv[p] = {"lines": len(cmds)}
            except OSError as e:
                inv[p] = {"error": str(e)}
        else:
            inv[p] = {"lines": 0, "missing": True}
    return inv


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--inventory", action="store_true")
    ap.add_argument("--sample", type=int, default=0)
    ap.add_argument("--out", default="data/samples_unlabeled.jsonl")
    args = ap.parse_args()

    if args.inventory or not args.sample:
        print(json.dumps(inventory(), indent=2))
        if not args.sample:
            return 0

    seen, recs = set(), []
    for p in dict.fromkeys([c for c in CANDIDATES if c]):
        if not os.path.isfile(p):
            continue
        for raw in read_history_file(p):
            text = clean_and_redact(raw)
            if not text or len(text) > 500 or text in seen:
                continue
            # skip obvious machine-generated noise
            if text.startswith("! ") or text.startswith("#"):
                continue
            seen.add(text)
            recs.append({"text": text, "label": None, "source": "history",
                         "sigil": None, "level_hint": None,
                         "annotator": None, "notes": f"from {os.path.basename(p)}"})
            if len(recs) >= args.sample:
                break
        if len(recs) >= args.sample:
            break

    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        for r in recs:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"wrote {len(recs)} redacted unlabeled samples -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
