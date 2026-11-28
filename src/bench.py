"""Latency bench: p50/p99 per-line routing time. Budget: p99 < 50 ms.

Usage: python3 src/bench.py --model models/router-v0.json --n 500
"""
import argparse
import json
import math
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from baseline import NB, Router  # noqa: E402
from schema import read_jsonl  # noqa: E402


def load_model(path):
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    nb = NB()
    nb.logprior = d["logprior"]
    nb.loglik = d["loglik"]
    nb.classes = tuple(d["classes"])
    return Router(nb)


def pct(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(math.ceil(p * len(xs)) - 1))]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="models/router-v0.json")
    ap.add_argument("--corpus", default="data/synthetic_seed.jsonl")
    ap.add_argument("--n", type=int, default=500)
    args = ap.parse_args()

    router = load_model(args.model)
    recs = read_jsonl(args.corpus)
    texts = [r["text"] for r in recs if r["text"]]
    while len(texts) < args.n:
        texts += texts
    texts = texts[:args.n]

    router.route(texts[0])  # warmup
    ts = []
    for t in texts:
        t0 = time.perf_counter()
        router.route(t)
        ts.append((time.perf_counter() - t0) * 1000)
    rep = {"n": len(ts), "p50_ms": round(pct(ts, 0.5), 3),
           "p99_ms": round(pct(ts, 0.99), 3),
           "max_ms": round(max(ts), 3),
           "budget_ms": 50, "pass": pct(ts, 0.99) < 50}
    print(json.dumps(rep, indent=2))
    return 0 if rep["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
