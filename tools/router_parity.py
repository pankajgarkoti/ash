#!/usr/bin/env python3
"""Dev-only router parity check: C hybrid+cnn vs the Python converged router.

Builds a deterministic labelled sample from data/*.jsonl, runs the Python
RouterState (classical+tinylm+cnn) and the compiled C probe on the same lines,
and reports the exact match rate plus confidence tolerance. Also reports how
often each agrees with the gold label, for context. No network, no secrets.

    python3 tools/router_parity.py
"""
import json
import os
import random
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
SAMPLE = "/tmp/opencode/router_sample.txt"
PY_TSV = "/tmp/opencode/router_py.tsv"
C_TSV = "/tmp/opencode/router_c.tsv"
C_BIN = "/tmp/opencode/router_parity"

POOL = ["data/gold_labels.jsonl", "data/agent_commands.jsonl",
        "data/voice_queries.jsonl", "data/hard_cases.jsonl",
        "data/system_docs.jsonl", "data/public_commands.jsonl"]

SMOKE = ["hi", "ls", "git status", "!ls", "what's in this dir",
         "?what's in this dir", "clean this up", "clean this up too",
         "? create a scratch file at L0"]


def build_sample():
    recs = []
    seen = set()
    for rel in POOL:
        p = os.path.join(ROOT, rel)
        if not os.path.isfile(p):
            continue
        with open(p, encoding="utf-8") as f:
            for line in f:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if r.get("label") not in ("command", "query"):
                    continue
                t = r.get("text", "")
                if not t or "\n" in t or "\t" in t or t in seen:
                    continue
                seen.add(t)
                recs.append((t, r["label"]))
    rnd = random.Random(7)
    rnd.shuffle(recs)
    chosen = recs[:400]
    # Always include the exact playground/smoke lines.
    for s in SMOKE:
        if s not in seen:
            chosen.append((s, "query" if s.startswith(("?", "what", "clean")) else "command"))
    with open(SAMPLE, "w", encoding="utf-8") as f:
        for t, _ in chosen:
            f.write(t + "\n")
    return chosen


def python_reference(chosen):
    sys.path.insert(0, SRC)
    import ash_router
    state = ash_router.RouterState()
    with open(PY_TSV, "w", encoding="utf-8") as f:
        for t, _ in chosen:
            d = state.route(t)
            f.write("%s\t%s\t%s\n" % (d["label"], d["confidence"], d.get("via", "")))


def c_reference():
    subprocess.run([
        "gcc", "-O2", "-I", os.path.join(ROOT, "Src"), "-o", C_BIN,
        os.path.join(ROOT, "tools", "router_parity.c"),
        os.path.join(ROOT, "Src", "ash_router.c"),
        os.path.join(ROOT, "Src", "ash_util.c"), "-lm"],
        check=True)
    with open(C_TSV, "w", encoding="utf-8") as f:
        subprocess.run([C_BIN, SAMPLE], stdout=f, check=True)


def main():
    chosen = build_sample()
    python_reference(chosen)
    c_reference()
    py = [l.rstrip("\n").split("\t") for l in open(PY_TSV, encoding="utf-8")]
    c = [l.rstrip("\n").split("\t") for l in open(C_TSV, encoding="utf-8")]
    assert len(py) == len(c) == len(chosen), (len(py), len(c), len(chosen))
    n = len(py)
    label_match = conf_match = both_match = 0
    max_conf_delta = 0.0
    mismatches = []
    for i, (p, cc, (t, gold)) in enumerate(zip(py, c, chosen)):
        pl, pc = p[0], float(p[1])
        cl, cf = cc[0], float(cc[1])
        d = abs(pc - cf)
        max_conf_delta = max(max_conf_delta, d)
        if pl == cl:
            label_match += 1
        if d <= 0.0011:
            conf_match += 1
        if pl == cl and d <= 0.0011:
            both_match += 1
        if pl != cl or d > 0.0011:
            mismatches.append((t, pl, pc, cl, cf, gold))
    py_gold = sum(1 for p, (_, g) in zip(py, chosen) if p[0] == g)
    c_gold = sum(1 for cc, (_, g) in zip(c, chosen) if cc[0] == g)
    print("ROUTER_PARITY sample=%d" % n)
    print("  label_match      = %d/%d (%.4f)" % (label_match, n, label_match / n))
    print("  conf_within_1e-3 = %d/%d (%.4f)" % (conf_match, n, conf_match / n))
    print("  full_match       = %d/%d (%.4f)" % (both_match, n, both_match / n))
    print("  max_conf_delta   = %.6f" % max_conf_delta)
    print("  python_vs_gold   = %d/%d (%.4f)" % (py_gold, n, py_gold / n))
    print("  c_vs_gold        = %d/%d (%.4f)" % (c_gold, n, c_gold / n))
    if mismatches:
        print("  first mismatches:")
        for m in mismatches[:8]:
            print("    %r py=%s/%.3f c=%s/%.3f gold=%s" % m)
    return 0 if both_match == n else 1


if __name__ == "__main__":
    raise SystemExit(main())
