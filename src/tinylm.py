"""Tiny-LM fallback for the low-confidence English slice. Stdlib only.

The classical router (rules + Naive-Bayes, trained on a 60-line synthetic
seed) is ~99% accurate on real command shapes but near chance (~45%) on the
low-confidence band (classical confidence < 0.8), which is almost entirely
short English voice fragments ("take it down", "Mm hmm") that are OOV for the
seed vocab.

This module is the minimal honest "tiny LM": NOT a transformer. It is a
binary logistic regression over hashed word unigrams/bigrams + char 3/4-grams
(feature-hashing trick, fixed-size weight vector), trained with balanced SGD
on CPU in seconds, serialized to a small JSON artifact. It is consulted ONLY
on the low-confidence slice; rules and high-confidence classical decisions
are never overridden, which is what keeps the FP budget (<0.5%) intact.

English only: `out_of_scope` / `mixed` / unlabeled lines never train and
never score. No model calls, no subprocesses, no network access.

Usage:
  python3 src/tinylm.py --train data/synthetic_seed.jsonl data/hard_cases.jsonl \\
      --eval data/voice_queries.jsonl --model-out models/tinylm-v0.json
  python3 src/tinylm.py --benchmark            # fixed disjoint-split protocol
  python3 src/tinylm.py --predict "take it down" --model models/tinylm-v0.json
"""

import argparse
import hashlib
import json
import math
import os
import random
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from baseline import train_router  # noqa: E402
from schema import read_jsonl, split_disjoint  # noqa: E402

BINARY = ("command", "query")
LOW_THRESH = 0.95   # classical confidence below this = uncertain slice
# (stress calibration: vhigh>=0.95 band is 99.6% accurate and stays;
#  everything below, incl. the 0.8-0.95 band at 70%, may be overridden)
TINY_THRESH = 0.7  # tiny-LM confidence needed to overrule classical NB


def _hash(feat: str, hsize: int) -> int:
    return int(hashlib.md5(feat.encode("utf-8")).hexdigest(), 16) % hsize


def featurize(text: str, hsize: int) -> list:
    """Deterministic hashed features: word 1/2-grams + char 3/4-grams."""
    words = re.findall(r"[a-z']+", text.lower())
    feats = set()
    for w in words:
        feats.add("w:" + w)
    for a, b in zip(words, words[1:]):
        feats.add("b:" + a + "+" + b)
    norm = re.sub(r"\s+", " ", text.lower()).strip()
    for n in (3, 4):
        for i in range(len(norm) - n + 1):
            feats.add(f"c{n}:" + norm[i:i + n])
    return sorted(_hash(f, hsize) for f in feats)


def sigmoid(x: float) -> float:
    if x >= 0:
        return 1.0 / (1.0 + math.exp(-x))
    e = math.exp(x)
    return e / (1.0 + e)


class TinyLM:
    """Hashed logistic regression: P(query | text). query=1, command=0."""

    def __init__(self, hsize: int = 8192):
        self.hsize = hsize
        self.w = [0.0] * hsize
        self.b = 0.0

    def proba_query(self, feats) -> float:
        return sigmoid(sum(self.w[i] for i in feats) + self.b)

    def predict(self, text: str):
        p = self.proba_query(featurize(text, self.hsize))
        if p >= 0.5:
            return "query", round(p, 3)
        return "command", round(1.0 - p, 3)

    def route(self, text: str):
        label, conf = self.predict(text)
        return {"label": label, "confidence": conf, "via": "tinylm"}

    def to_dict(self):
        return {"hsize": self.hsize, "weights": self.w, "bias": self.b,
                "kind": "hash-lr-v0"}

    @staticmethod
    def from_dict(d):
        m = TinyLM(hsize=d["hsize"])
        if len(d["weights"]) != d["hsize"]:
            raise ValueError("weight vector size mismatch")
        m.w = list(d["weights"])
        m.b = float(d["bias"])
        return m


def train_tinylm(recs, hsize=8192, epochs=30, lr=0.2, l2=1e-6, seed=7):
    """Balanced SGD on English binary lines only. Returns (model, info).

    Class-balanced: per-example weight is inverse class frequency, so the
    query-heavy voice corpus cannot drown the command class (FP guard).
    """
    data = [(t, 1 if y == "query" else 0)
            for t, y in ((r["text"], r["label"]) for r in recs)
            if y in BINARY]
    if not data:
        raise ValueError("no command/query lines to train on")
    n_pos = sum(y for _, y in data)
    n_neg = len(data) - n_pos
    if n_pos == 0 or n_neg == 0:
        raise ValueError("need both classes to train")
    # Balanced weights: each class contributes half the gradient mass.
    w_pos = len(data) / (2.0 * n_pos)
    w_neg = len(data) / (2.0 * n_neg)

    model = TinyLM(hsize=hsize)
    rnd = random.Random(seed)
    feats = [(featurize(t, hsize), y) for t, y in data]
    for _ in range(epochs):
        rnd.shuffle(feats)
        for fx, y in feats:
            p = model.proba_query(fx)
            cw = w_pos if y == 1 else w_neg
            err = (p - y) * cw
            for i in fx:
                model.w[i] -= lr * (err + l2 * model.w[i])
            model.b -= lr * err
    info = {"train_n": len(data), "train_query": n_pos,
            "train_command": n_neg, "epochs": epochs, "lr": lr,
            "hsize": hsize, "seed": seed}
    return model, info


def hybrid_route(classical, tiny, text: str,
                 low_thresh: float = LOW_THRESH,
                 tiny_thresh: float = TINY_THRESH):
    """Rules/high-confidence classical decisions are never overridden.

    The tiny model only speaks on the uncertain slice (classical went
    through NB with confidence < low_thresh), and only when it is itself
    confident (>= tiny_thresh). Anything else keeps the classical label,
    which downstream routes to the one-line confirm, never silent agent.
    """
    out = classical.route(text)
    if out["via"] != "nb" or out["confidence"] >= low_thresh:
        return dict(out, via=out["via"] + "+hybrid-keep")
    tlab, tconf = tiny.predict(text)
    if tconf >= tiny_thresh:
        return {"label": tlab, "confidence": tconf, "via": "tinylm-override"}
    return dict(out, via=out["via"] + "+hybrid-keep")


# Gold + CLEAN-corpora pool only (28 Nov gold-merge): agent-curated gold
# labels plus command-clean corpora. The old mechanical opencode_queries,
# bus_queries, public_queries labels are RETIRED (their source text survives
# only as relabeled lines inside data/gold_labels.jsonl). `excluded` /
# `out_of_scope` / `mixed` lines never train: load_english_binary keeps
# command/query only, and voice contributes its English queries only.
POOL_FILES = ["data/gold_labels.jsonl",
              "data/agent_commands.jsonl",
              "data/voice_queries.jsonl",
              "data/hard_cases.jsonl",
              "data/system_docs.jsonl",
              "data/public_commands.jsonl"]


def load_english_binary(paths):
    recs = []
    for p in paths:
        if not os.path.isfile(p):
            continue
        for r in read_jsonl(p):
            if r["label"] in BINARY:
                recs.append(r)
    return recs


def deterministic_split(recs, eval_frac=0.2, seed=7):
    """Session/source-disjoint split (delegates to schema.split_disjoint).

    Groups by (source, session), falls back to (source, text) for legacy
    records without a session key. No session — and no text — lands on both
    sides. Deterministic for a given (recs, eval_frac, seed).
    """
    return split_disjoint(recs, eval_frac=eval_frac, seed=seed)


def evaluate(router_route, recs):
    n = fp = fn = 0
    tot_cmd = tot_q = 0
    for r in recs:
        if r["label"] not in BINARY:
            continue
        out = router_route(r["text"])["label"]
        n += 1
        if r["label"] == "command":
            tot_cmd += 1
            fp += (out == "query")
        else:
            tot_q += 1
            fn += (out == "command")
    return {"n": n,
            "accuracy": round((n - fp - fn) / n, 4) if n else 0.0,
            "fp": fp, "fn": fn,
            "fp_rate": round(fp / tot_cmd, 4) if tot_cmd else 0.0,
            "fn_rate": round(fn / tot_q, 4) if tot_q else 0.0}


def bench_latency(route_fn, texts, n=2000):
    ts = (texts * ((n // max(1, len(texts))) + 1))[:n]
    route_fn(ts[0])  # warmup
    ds = []
    for t in ts:
        t0 = time.perf_counter()
        route_fn(t)
        ds.append((time.perf_counter() - t0) * 1000)
    ds.sort()
    return {"n": len(ds),
            "p50_ms": round(ds[int(0.50 * (len(ds) - 1))], 3),
            "p99_ms": round(ds[int(0.99 * (len(ds) - 1))], 3),
            "max_ms": round(ds[-1], 3)}


def run_benchmark(seed=7, train_files=None, eval_override=None):
    """Expanded protocol (28 Nov): classical AND tiny train on the train side
    of the session-disjoint split over the full pooled corpus; eval is the
    disjoint 20% (whole sessions/sources held out). Low-band comparison uses
    classical confidence < LOW_THRESH on the held-out set. The FP gate is a
    deterministic 2000-line sample of held-out command sessions.

    Optional v2 shape: train_files overrides POOL_FILES; eval_override (a
    record list, e.g. data/eval-v2.jsonl) replaces the split eval, with the
    train side scrubbed of every eval session and text so disjointness holds.
    Defaults preserve the original protocol exactly.
    """
    pool = load_english_binary(train_files or POOL_FILES)
    if eval_override is not None:
        tiny_ev = [r for r in eval_override if r["label"] in BINARY]
        ev_keys = {(str(r.get("source")), str(r.get("session") or r["text"]))
                   for r in tiny_ev}
        ev_texts = {r["text"] for r in tiny_ev}
        tiny_tr = [r for r in pool
                   if (str(r.get("source")),
                       str(r.get("session") or r["text"])) not in ev_keys
                   and r["text"] not in ev_texts]
    else:
        tiny_tr, tiny_ev = deterministic_split(pool, eval_frac=0.2, seed=seed)
    classical = train_router(tiny_tr)
    # Adaptive SGD budget: keep total updates ~600k regardless of pool size.
    epochs = max(2, 600000 // max(1, len(tiny_tr)))
    tiny, tinfo = train_tinylm(tiny_tr, seed=seed, epochs=epochs)

    low_ev = [r for r in tiny_ev
              if classical.route(r["text"])["confidence"] < LOW_THRESH]
    rep = {
        "seed": seed, "low_thresh": LOW_THRESH, "tiny_thresh": TINY_THRESH,
        "pool_n": len(pool), "tiny_train_n": len(tiny_tr),
        "eval_n": len(tiny_ev), "lowband_n": len(low_ev),
        "classical_eval": evaluate(classical.route, tiny_ev),
        "tiny_eval": evaluate(tiny.route, tiny_ev),
        "classical_lowband": evaluate(classical.route, low_ev),
        "tiny_lowband": evaluate(tiny.route, low_ev),
        "hybrid_eval": evaluate(
            lambda t: hybrid_route(classical, tiny, t), tiny_ev),
        "hybrid_lowband": evaluate(
            lambda t: hybrid_route(classical, tiny, t), low_ev),
    }
    # FP gate: deterministic 2000-line sample of HELD-OUT command sessions
    # (eval side only — never trained on) through the hybrid path.
    cmds = [r for r in tiny_ev if r["label"] == "command"]
    rnd = random.Random(seed)
    rnd.shuffle(cmds)
    fp_sample = cmds[:2000]
    hybrid_fp = evaluate(lambda t: hybrid_route(classical, tiny, t), fp_sample)
    tiny_fp = evaluate(tiny.route, fp_sample)
    rep["hybrid_agent_fp"] = {"n": hybrid_fp["n"], "fp": hybrid_fp["fp"],
                             "fp_rate": hybrid_fp["fp_rate"]}
    rep["tiny_agent_fp_raw"] = {"n": tiny_fp["n"], "fp": tiny_fp["fp"],
                                "fp_rate": tiny_fp["fp_rate"]}
    rep["classical_latency"] = bench_latency(classical.route,
                                            [r["text"] for r in tiny_ev])
    rep["tiny_latency"] = bench_latency(tiny.route,
                                       [r["text"] for r in tiny_ev])
    rep["tiny_train"] = tinfo
    return rep, classical, tiny


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--train", action="append", default=[])
    ap.add_argument("--eval", action="append", default=[])
    ap.add_argument("--split-eval-frac", type=float, default=0.2)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--model-out", default="models/tinylm-v0.json")
    ap.add_argument("--predict", default=None)
    ap.add_argument("--benchmark", action="store_true")
    ap.add_argument("--epochs", type=int, default=30)
    ap.add_argument("--lr", type=float, default=0.2)
    ap.add_argument("--hsize", type=int, default=8192)
    ap.add_argument("--train-pool", action="append", default=[],
                    help="override POOL_FILES for --benchmark (repeatable)")
    ap.add_argument("--eval-file", default=None,
                    help="score --benchmark on this JSONL instead of the "
                    "split-eval side (train side is scrubbed of its sessions)")
    args = ap.parse_args()

    if args.benchmark:
        ev_override = None
        if args.eval_file:
            ev_override = [r for r in read_jsonl(args.eval_file)
                           if r["label"] in BINARY]
        rep, _, tiny = run_benchmark(
            seed=args.seed, train_files=args.train_pool or None,
            eval_override=ev_override)
        os.makedirs(os.path.dirname(args.model_out) or ".", exist_ok=True)
        with open(args.model_out, "w", encoding="utf-8") as f:
            json.dump(tiny.to_dict(), f)
        rep["model_out"] = args.model_out
        rep["model_bytes"] = os.path.getsize(args.model_out)
        print(json.dumps(rep, indent=2))
        print(f"model -> {args.model_out} ({rep['model_bytes']} bytes)")
        return 0

    if not args.train:
        print("need --train <jsonl> [...] or --benchmark", file=sys.stderr)
        return 2
    tr = load_english_binary(args.train)
    tiny, tinfo = train_tinylm(tr, hsize=args.hsize, epochs=args.epochs,
                              lr=args.lr, seed=args.seed)
    os.makedirs(os.path.dirname(args.model_out) or ".", exist_ok=True)
    with open(args.model_out, "w", encoding="utf-8") as f:
        json.dump(tiny.to_dict(), f)
    out = dict(tinfo)
    out["model_out"] = args.model_out
    out["model_bytes"] = os.path.getsize(args.model_out)
    if args.eval:
        ev_all = load_english_binary(args.eval)
        # Guard against leakage: drop eval lines seen verbatim in train.
        tr_texts = {r["text"] for r in tr}
        ev = [r for r in ev_all if r["text"] not in tr_texts]
        out["eval_n"] = len(ev)
        out["eval_dropped_overlap"] = len(ev_all) - len(ev)
        out["tiny_eval"] = evaluate(tiny.route, ev)
        classical = train_router(
            load_english_binary(["data/synthetic_seed.jsonl"]))
        out["classical_eval"] = evaluate(classical.route, ev)
    print(json.dumps(out, indent=2))
    if args.predict:
        print(json.dumps({"text": args.predict, **tiny.route(args.predict)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
