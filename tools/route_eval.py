#!/usr/bin/env python3
"""Route a labelled JSONL file through the shipped C `ash-route` builtin.

The texts are handed to a single built zsh process as NUL-delimited argv
values, so multi-line and whitespace-heavy lines reach the builtin byte for
byte. No Python model and no freshly compiled probe are used: this measures
exactly the binary at `zsh` with its compiled-in weights.

    python3 tools/route_eval.py data/eval-v2.jsonl --zsh ./Src/zsh \
        --out /tmp/opencode/route-eval.json
"""
import argparse
import collections
import csv
import json
import os
import subprocess
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = 'while IFS= read -r -d "" line; do ash-route "$line"; done'


def run(zsh, texts, env):
    with tempfile.NamedTemporaryFile(prefix="ocrouter-input-", delete=False) as f:
        for t in texts:
            f.write(t.encode("utf-8") + b"\0")
        path = f.name
    try:
        with open(path, "rb") as f:
            p = subprocess.run([zsh, "-fc", SCRIPT], stdin=f,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               env=env, check=True)
    finally:
        os.unlink(path)
    decisions = []
    for line in p.stdout.decode("utf-8", "replace").splitlines():
        if line.startswith("DECISION\t"):
            decisions.append(json.loads(line[len("DECISION\t"):]))
    if len(decisions) != len(texts):
        raise SystemExit("DECISION count %d != input count %d; stderr=%s" %
                         (len(decisions), len(texts),
                          p.stderr.decode("utf-8", "replace")[:500]))
    return decisions


def measure(zsh, path, out, env=None):
    if path.endswith(".csv"):
        with open(path, newline="", encoding="utf-8") as f:
            recs = list(csv.DictReader(f))
    else:
        recs = [json.loads(l) for l in open(path, encoding="utf-8")]
    recs = [r for r in recs if r.get("label") in ("command", "query")]
    decisions = run(zsh, [r["text"] for r in recs], env or os.environ.copy())
    stats = collections.Counter()
    errors = []
    for r, d in zip(recs, decisions):
        gold, pred = r["label"], d["label"]
        stats["n"] += 1
        if gold == "query" and pred == "command":
            stats["fn"] += 1
        elif gold == "command" and pred == "query":
            stats["fp"] += 1
        elif gold == pred:
            stats["ok"] += 1
        stats["gold_" + gold] += 1
        stats["pred_" + pred] += 1
        if gold != pred:
            errors.append({"text": r["text"][:300], "gold": gold,
                           "pred": pred, "source": r.get("source"),
                           "session": r.get("session"),
                           "conf": d.get("confidence"), "via": d.get("via"),
                           "hybrid": d.get("hybrid"), "cnn": d.get("cnn")})
    result = {"file": os.path.relpath(path, ROOT), "zsh": zsh,
              "counts": dict(stats), "errors": errors}
    json.dump(result, open(out, "w", encoding="utf-8"), indent=1)
    print("%s zsh=%s n=%d q=%d c=%d FN=%d FP=%d acc=%.4f -> %s" %
          (result["file"], zsh, stats["n"], stats["gold_query"],
           stats["gold_command"], stats["fn"], stats["fp"],
           (stats["ok"] / stats["n"]) if stats["n"] else 0, out))
    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+")
    ap.add_argument("--zsh", default=os.path.join(ROOT, "Src", "zsh"))
    ap.add_argument("--tag", default="eval")
    ap.add_argument("--outdir", default="/tmp/opencode")
    a = ap.parse_args()
    os.makedirs(a.outdir, exist_ok=True)
    env = os.environ.copy()
    env["ASH_TRANSCRIPT_DIR"] = os.path.join(a.outdir, "ocrouter-transcripts")
    for f in a.files:
        label = os.path.basename(f).replace(".jsonl", "").replace(".csv", "")
        measure(a.zsh, f, os.path.join(a.outdir, "%s-%s.json" % (a.tag, label)), env)


if __name__ == "__main__":
    main()
