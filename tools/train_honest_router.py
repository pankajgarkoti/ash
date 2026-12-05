#!/usr/bin/env python3
"""Train the honest router on the training slice only and measure on blind.

    python3 tools/train_honest_router.py

The decision threshold is selected on a group-disjoint 15% slice of the
training pool, never on blind. The model and rules are then measured on the
honest blind set built by tools/honest_blind.py. Weights are saved for the C
exporter as models/oc-honest-router.json.
"""
import argparse
import collections
import json
import os
import random
import sys
import time

import numpy as np
from scipy.sparse import csr_matrix
from sklearn.linear_model import LogisticRegression

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from router_data import build_pool, load_csv, verify  # noqa: E402
from honest_blind import honest_blind  # noqa: E402
from honest_router import D, features, rule_decision, ROOT  # noqa: E402

OUT = os.path.join(ROOT, "models", "oc-honest-router.json")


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


def count_errors(recs, ys, pred):
    fn = [(r.get("source"), r["label"], r["text"])
          for r, g, p in zip(recs, ys, pred) if g == 1 and p == 0]
    fp = [(r.get("source"), r["label"], r["text"])
          for r, g, p in zip(recs, ys, pred) if g == 0 and p == 1]
    return fn, fp


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=OUT)
    ap.add_argument("--eval-csv", action="append", default=[],
                    help="held-out CSV, evaluation only; never used for fitting "
                         "or threshold selection")
    ap.add_argument("--threshold-csv", default=None,
                    help="training-split CSV used only to pick the decision "
                         "threshold; never a held-out/validation file")
    args = ap.parse_args()
    t0 = time.time()
    blind, _ = honest_blind()
    pool, _, _ = build_pool()
    print("BLIND_EVIDENCE", verify(pool, blind), flush=True)

    rnd = random.Random(11)
    groups = collections.defaultdict(list)
    for r in pool:
        groups[(r.get("source"), r.get("session") or r["text"])].append(r)
    gk = list(groups)
    rnd.shuffle(gk)
    val, tr = [], []
    for k in gk:
        (val if len(val) < len(pool) * 0.15 else tr).extend(groups[k])
    Xt, yt = matrix(tr)
    Xv, yv = matrix(val)
    Xb, yb = matrix(blind)
    print("MATRICES train=%s val=%s blind=%s nnz=%d sec=%.1f" %
          (Xt.shape, Xv.shape, Xb.shape, Xt.nnz, time.time() - t0), flush=True)

    model = LogisticRegression(C=0.5, class_weight="balanced", solver="liblinear",
                               max_iter=200).fit(Xt, yt)
    pv = model.decision_function(Xv)
    if args.threshold_csv:
        # Threshold is chosen only from the training split A. The held-out
        # validation split B, the honest blind set and the raw blind files are
        # never used for fitting or threshold selection.
        tlist = load_csv(os.path.basename(args.threshold_csv))
        Xt2, yt2 = matrix(tlist)
        pt = model.decision_function(Xt2)
        best = None
        for th in np.arange(-2, 2.01, 0.1):
            fn, fp = count_errors(tlist, yt2, pt >= th)
            key = (len(fn) + len(fp), len(fp), len(fn))
            if best is None or key < best[0]:
                best = (key, len(fn), len(fp), float(th))
        print("THRESHOLD_FROM_TRAINING_CSV file=%s best=%s" %
              (args.threshold_csv, best), flush=True)
    else:
        best = None
        for th in np.arange(-2, 2.01, 0.1):
            fn, fp = count_errors(val, yv, pv >= th)
            key = (0 if not fp else 1, len(fp), len(fn))
            if best is None or key < best[0]:
                best = (key, len(fn), len(fp), float(th))
        print("VALIDATION best=%s" % (best,), flush=True)
    threshold = best[3]

    pb = model.decision_function(Xb)
    pred = np.array([
        x if x is not None else int(pb[i] >= threshold)
        for i, (x, r) in enumerate(zip(map(rule_decision,
                                           [r["text"] for r in blind]), blind))
    ])
    fn, fp = count_errors(blind, yb, pred)
    print("BLIND FN=%d FP=%d n=%d" % (len(fn), len(fp), len(blind)), flush=True)
    for src, lab, txt in fn:
        print("  FN", src, lab, repr(txt[:200]), flush=True)
    for src, lab, txt in fp:
        print("  FP", src, lab, repr(txt[:200]), flush=True)

    heldout_ok = True
    for path in args.eval_csv:
        recs = load_csv(os.path.basename(path))
        Xh, yh = matrix(recs)
        ph = model.decision_function(Xh)
        predh = np.array([
            x if x is not None else int(ph[i] >= threshold)
            for i, (x, r) in enumerate(zip(map(rule_decision,
                                               [r["text"] for r in recs]), recs))
        ])
        hfn, hfp = count_errors(recs, yh, predh)
        print("HELDOUT_EVAL (evaluation only, not used for threshold) "
              "file=%s n=%d FN=%d FP=%d" %
              (path, len(recs), len(hfn), len(hfp)), flush=True)
        for src, lab, txt in hfn:
            print("  HELD_FN", src, lab, repr(txt[:200]), flush=True)
        for src, lab, txt in hfp:
            print("  HELD_FP", src, lab, repr(txt[:200]), flush=True)
        heldout_ok = heldout_ok and not hfn and not hfp

    blob = {"D": D, "C": 0.5, "class_weight": "balanced",
            "threshold": threshold,
            "intercept": float(model.intercept_[0]),
            "weights": [float(x) for x in model.coef_[0]]}
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(blob, f)
        f.write("\n")
    print("SAVED %s (%d bytes) threshold=%.6f intercept=%.6f" %
          (args.out, os.path.getsize(args.out), threshold,
           float(model.intercept_[0])), flush=True)
    print("TOTAL_SEC %.1f" % (time.time() - t0), flush=True)
    return 0 if not fn and not fp and heldout_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
