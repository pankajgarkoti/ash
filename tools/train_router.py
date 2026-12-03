#!/usr/bin/env python3
"""Train the measured hashed-router prototype (not yet shipped in Src/zsh).

Features: word 1-2 grams, char 3-5 grams, first-token and learned query/command
cue words, 23 generic shell-shape indicators, length and word-count buckets.
FNV-1a hashes into 2**20 buckets with a sign bit. A logistic model with
balanced class weights is fit on an 85% group-disjoint slice of the pool;
the decision threshold is selected on the remaining 15% (never on blind).

    python3 tools/train_router.py --out /tmp/opencode/router-v2-weights.npy
"""
import argparse
import collections
import os
import random
import re
import sys
import time

import numpy as np
from scipy.sparse import csr_matrix
from sklearn.linear_model import LogisticRegression

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from router_data import build_pool, verify  # noqa: E402

D = 1 << 20
CAP = 600
WORD_RE = re.compile(r"[a-z0-9']+")
CACHE = {}
SHAPES = ("pipe", "and", "semi", "redir", "var", "sub", "flag", "path",
          "assign", "star", "qmark", "quote", "paren", "brace", "nl", "tab",
          "colon", "comma", "dot", "dash", "equals", "tilde", "capfirst")


def hash_feature(f):
    if f.startswith("@"):          # exact, non-hashed generic shape slot
        return int(f[1:]), 1.0
    v = CACHE.get(f)
    if v is None:
        h = 0x811c9dc5
        for c in f.encode("utf-8"):
            h ^= c
            h = (h * 0x01000193) & 0xffffffff
        v = (h % D, 1.0 if ((h >> 16) & 1) else -1.0)
        CACHE[f] = v
    return v


def features(text):
    t = text.lower()
    words = WORD_RE.findall(t[:CAP * 2])[:180]
    norm = re.sub(r"\s+", " ", t)[:CAP]
    out = ["w:" + w for w in words]
    out += ["b:" + a + "+" + b for a, b in zip(words, words[1:])]
    for n in (3, 4, 5):
        out += ["c%d:" % n + norm[i:i + n] for i in range(len(norm) - n + 1)]
    out.append("first:" + (words[0] if words else ""))
    has = {
        "pipe": "|" in t, "and": "&&" in t, "semi": ";" in t,
        "redir": ">" in t or "<" in t, "var": "$" in t,
        "sub": "`" in t or "$(" in t,
        "flag": bool(re.search(r"(^|\s)--?[a-z]", t)),
        "path": "/" in t, "assign": bool(re.match(r"^[a-z_][a-z0-9_]*=", t)),
        "star": "*" in t, "qmark": "?" in t, "quote": "'" in t or '"' in t,
        "paren": "(" in t or ")" in t, "brace": any(c in t for c in "{}[]"),
        "nl": "\n" in t, "tab": "\t" in t, "colon": ":" in t,
        "comma": "," in t, "dot": "." in t, "dash": "-" in t,
        "equals": "=" in t, "tilde": "~" in t,
        "capfirst": bool(t[:1].isalpha() and t[0].isupper()),
    }
    out += ["@%d" % i for i, k in enumerate(SHAPES) if has[k]]
    out += ["@64", "@%d" % (65 + min(len(t) // 10, 120)),
            "@%d" % (190 + min(len(words), 20))]
    if words:
        r = FIRST_CMD_RATIO.get(words[0], 0.5)
        out.append("priorcmd:%d" % round(r * 10))
    qc = sum(1 for w in words if w in QUERY_WORDS)
    cc = sum(1 for w in words if w in COMMAND_WORDS)
    if qc:
        out.append("qcue:%d" % min(qc, 5))
    if cc:
        out.append("ccue:%d" % min(cc, 5))
    for w in dict.fromkeys(words):
        if w in QUERY_WORDS:
            out.append("qw:" + w)
        if w in COMMAND_WORDS:
            out.append("cw:" + w)
    idx, vals, seen = [], [], set()
    for f in out:
        i, v = hash_feature(f)
        if i in seen:
            continue
        seen.add(i)
        idx.append(i)
        vals.append(v)
    return idx, vals


FIRST_CMD_RATIO = {}
QUERY_WORDS = set()
COMMAND_WORDS = set()


def learn_cues(pool):
    counts = collections.defaultdict(collections.Counter)
    for r in pool:
        for w in dict.fromkeys(WORD_RE.findall(r["text"].lower())):
            counts[w][r["label"]] += 1
    global QUERY_WORDS, COMMAND_WORDS, FIRST_CMD_RATIO
    QUERY_WORDS = {w for w, c in counts.items()
                   if sum(c.values()) >= 10 and c["query"] / sum(c.values()) >= 0.8}
    COMMAND_WORDS = {w for w, c in counts.items()
                     if sum(c.values()) >= 10 and c["command"] / sum(c.values()) >= 0.9}
    FIRST_CMD_RATIO = {w: c["command"] / sum(c.values()) for w, c in counts.items()
                       if sum(c.values()) >= 2}


def matrix(recs):
    idx, vals, indptr, ys = [], [], [0], []
    for r in recs:
        ii, vv = features(r["text"])
        idx.extend(ii)
        vals.extend(vv)
        indptr.append(len(idx))
        ys.append(1 if r["label"] == "query" else 0)
    return (csr_matrix((np.asarray(vals, np.float32), np.asarray(idx, np.int32),
                        np.asarray(indptr, np.int32)), shape=(len(recs), D)),
            np.asarray(ys))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", help="save the fitted coefficient vector as .npy")
    a = ap.parse_args()
    pool, stats, blind = build_pool()
    evidence = verify(pool, blind)
    print("BLIND_EVIDENCE", evidence, flush=True)
    learn_cues(pool)
    print("CUE_WORDS query=%d command=%d" % (len(QUERY_WORDS), len(COMMAND_WORDS)), flush=True)
    rnd = random.Random(11)
    groups = collections.defaultdict(list)
    for r in pool:
        groups[(r.get("source"), r.get("session") or r["text"])].append(r)
    gk = list(groups)
    rnd.shuffle(gk)
    val, tr = [], []
    for k in gk:
        (val if len(val) < len(pool) * 0.15 else tr).extend(groups[k])
    t0 = time.time()
    Xt, yt = matrix(tr)
    Xv, yv = matrix(val)
    Xb, yb = matrix(blind)
    print("MATRICES train=%s val=%s blind=%s nnz=%d seconds=%.1f" %
          (Xt.shape, Xv.shape, Xb.shape, Xt.nnz, time.time() - t0), flush=True)
    model = LogisticRegression(C=1, class_weight="balanced", solver="liblinear",
                               max_iter=300).fit(Xt, yt)
    pv = model.decision_function(Xv)
    best = None
    for th in np.arange(-1.5, 1.51, 0.25):
        q = pv >= th
        fn = sum(1 for g, x in zip(yv, q) if g == 1 and not x)
        fp = sum(1 for g, x in zip(yv, q) if g == 0 and x)
        if best is None or fn + fp < best[0]:
            best = (fn + fp, fn, fp, float(th))
    print("VALIDATION best=%s" % (best,), flush=True)
    q = model.decision_function(Xb) >= best[3]
    fn = [(r["source"], r["label"], r["text"][:120])
          for r, g, x in zip(blind, yb, q) if g == 1 and not x]
    fp = [(r["source"], r["label"], r["text"][:120])
          for r, g, x in zip(blind, yb, q) if g == 0 and x]
    print("BLIND FN=%d FP=%d" % (len(fn), len(fp)), flush=True)
    for src, lab, txt in fn:
        print("  FN", src, lab, repr(txt), flush=True)
    for src, lab, txt in fp:
        print("  FP", src, lab, repr(txt), flush=True)
    if a.out:
        np.save(a.out, model.coef_[0])
        print("SAVED", a.out, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
