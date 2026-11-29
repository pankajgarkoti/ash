"""Model bake-off on the expanded corpus (override 3, 28 Nov).

Every candidate trains on the SAME session-disjoint train side and is scored
on the SAME held-out eval side (seed 7, eval_frac 0.2 over tinylm.POOL_FILES),
plus the same deterministic 2000-line held-out command FP probe and the same
per-line latency loop on this machine. p99 < 50 ms is the only hard gate; the
FP budget (<0.5%) holds structurally only where the hybrid gate wraps the
model — standalone numbers are reported raw.

Candidates (each failure is recorded, never fatal):
  hashLR   stdlib hashed-LR (src/tinylm.py) — reference
  skl_lr   sklearn TF-IDF (word 1-2 + char_wb 3-5, 100k feats) + balanced LR
  skl_svc  same vectorizer + LinearSVC (fixed 0.9 confidence)
  cnn      torch char-CNN from scratch, CPU, 2 epochs, full train side
  bert     prajjwal1/bert-tiny fine-tune, CPU fp32, 8k stratified subsample,
           2 epochs (COMPUTE-CAPPED probe — disclosed; full-corpus CPU
           fine-tune is hours, GPU would need paid spend -> bus and WAIT)
  onnx8    bert-tiny exported to ONNX + dynamic INT8 quant, ort CPU latency

Usage: python3 src/bakeoff.py [--out data/bakeoff-report.md] [--seed 7]
"""

import argparse
import json
import os
import random
import sys
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from tinylm import (POOL_FILES, LOW_THRESH, load_english_binary,  # noqa: E402
                    deterministic_split, evaluate, bench_latency,
                    train_tinylm)

SEED = 7


def fp_probe_sample(ev, seed=SEED, n=2000):
    cmds = [r for r in ev if r["label"] == "command"]
    rnd = random.Random(seed)
    rnd.shuffle(cmds)
    return cmds[:n]


def summarize(name, route_fn, tr, ev, low_ev, probe, train_info):
    rep = {
        "model": name,
        "eval": evaluate(route_fn, ev),
        "lowband": evaluate(route_fn, low_ev),
        "fp_probe": evaluate(route_fn, probe),
        "latency": bench_latency(route_fn, [r["text"] for r in ev]),
        "train": train_info,
    }
    e, l, f = rep["eval"], rep["lowband"], rep["fp_probe"]
    print(f"[{name}] eval acc={e['accuracy']} fp={e['fp_rate']} fn={e['fn_rate']} "
          f"| low acc={l['accuracy']} fp={l['fp_rate']} "
          f"| probe fp={f['fp_rate']} "
          f"| p50/p99={rep['latency']['p50_ms']}/{rep['latency']['p99_ms']}ms",
          flush=True)
    return rep


def run_skl(tr, ev, low_ev, probe, kind):
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.svm import LinearSVC
    texts = [r["text"] for r in tr]
    y = [1 if r["label"] == "query" else 0 for r in tr]
    vec = TfidfVectorizer(analyzer="word", ngram_range=(1, 2),
                          max_features=60000, sublinear_tf=True)
    Xtr = vec.fit_transform(texts)
    info = {"vectorizer": "tfidf word1-2 60k", "train_n": len(tr)}
    if kind == "lr":
        clf = LogisticRegression(class_weight="balanced", max_iter=200,
                                 C=1.0, n_jobs=1)
        clf.fit(Xtr, y)
        info["clf"] = "LogisticRegression balanced C=1"

        def route(t):
            p = clf.predict_proba(vec.transform([t]))[0][1]
            return {"label": "query" if p >= 0.5 else "command",
                    "confidence": round(max(p, 1 - p), 3), "via": "skl-lr"}
    else:
        clf = LinearSVC(class_weight="balanced", C=0.5, max_iter=2000)
        clf.fit(Xtr, y)
        info["clf"] = "LinearSVC balanced C=0.5"

        def route(t):
            d = clf.decision_function(vec.transform([t]))[0]
            lab = "query" if d >= 0 else "command"
            return {"label": lab, "confidence": 0.9, "via": "skl-svc"}
    import pickle
    blob = pickle.dumps((vec, clf))
    info["bytes"] = len(blob)
    return summarize(f"skl_{kind}", route, tr, ev, low_ev, probe, info)


def run_cnn(tr, ev, low_ev, probe):
    import torch
    import torch.nn as nn
    torch.manual_seed(SEED)
    ALPH = "abcdefghijklmnopqrstuvwxyz0123456789 ,.;:!?()[]{}<>|/-_+=*&^%$#@~'\"\\\n"
    ci = {c: i + 1 for i, c in enumerate(ALPH)}

    def enc(t, L=160):
        v = [ci.get(c.lower(), 0) for c in t[:L]]
        return v + [0] * (L - len(v))

    class CNN(nn.Module):
        def __init__(self):
            super().__init__()
            self.emb = nn.Embedding(len(ci) + 1, 32)
            self.c1 = nn.Conv1d(32, 128, 5, padding=2)
            self.c2 = nn.Conv1d(128, 128, 5, padding=2)
            self.fc = nn.Linear(128, 2)

        def forward(self, x):
            x = self.emb(x).transpose(1, 2).relu()
            x = torch.relu(self.c1(x)).max(dim=2).values
            return self.fc(x)

    net = CNN()
    opt = torch.optim.Adam(net.parameters(), lr=1e-3)
    lossf = nn.CrossEntropyLoss()
    X = torch.tensor([enc(r["text"]) for r in tr])
    Y = torch.tensor([1 if r["label"] == "query" else 0 for r in tr])
    net.train()
    t0 = time.time()
    for ep in range(2):
        perm = torch.randperm(len(X))
        for i in range(0, len(X), 512):
            b = perm[i:i + 512]
            opt.zero_grad()
            loss = lossf(net(X[b]), Y[b])
            loss.backward()
            opt.step()
    info = {"arch": "char-emb32 conv128x2 maxpool linear",
            "train_n": len(tr), "epochs": 2, "train_s": round(time.time() - t0, 1)}
    net.eval()

    def route(t):
        with torch.no_grad():
            p = torch.softmax(net(torch.tensor([enc(t)])),
                              dim=1)[0][1].item()
        return {"label": "query" if p >= 0.5 else "command",
                "confidence": round(max(p, 1 - p), 3), "via": "cnn"}
    n_params = sum(p.numel() for p in net.parameters())
    info["params"] = n_params
    torch.save(net.state_dict(), "models/bakeoff-cnn.pt")
    info["bytes"] = os.path.getsize("models/bakeoff-cnn.pt")
    out = summarize("cnn", route, tr, ev, low_ev, probe, info)
    out["_net"] = net
    return out


def run_bert(tr, ev, low_ev, probe):
    import torch
    from transformers import (BertTokenizer, BertConfig,
                              BertForSequenceClassification)
    MID = "prajjwal1/bert-tiny"
    # NOTE: AutoTokenizer/AutoConfig fail for this snapshot (no
    # tokenizer_config/tokenizer.json in cache; hub config.json lacks
    # model_type, which transformers 5.x Auto* requires). Direct classes
    # with the same WordPiece vocab (30,522 entries, verified).
    try:
        tok = BertTokenizer.from_pretrained(MID, trust_remote_code=False)
    except Exception:
        from huggingface_hub import snapshot_download
        snap = snapshot_download(MID)
        import glob as _g
        vocab = _g.glob(snap + "/**/vocab.txt", recursive=True)[0]
        tok = BertTokenizer(vocab_file=vocab, do_lower_case=True)
    import json as _json
    import urllib.request as _url
    cfg_d = _json.loads(_url.urlopen(
        "https://huggingface.co/prajjwal1/bert-tiny/resolve/main/config.json",
        timeout=60).read().decode())
    cfg = BertConfig(**cfg_d, num_labels=2)
    model = BertForSequenceClassification.from_pretrained(
        MID, config=cfg, trust_remote_code=False)
    # COMPUTE-CAPPED: stratified 8k subsample, disclosed.
    rnd = random.Random(SEED)
    q = [r for r in tr if r["label"] == "query"]
    c = [r for r in tr if r["label"] == "command"]
    rnd.shuffle(q)
    rnd.shuffle(c)
    sub = q[:4000] + c[:4000]
    rnd.shuffle(sub)
    info = {"base": MID, "license": "Apache-2.0",
            "subsample": len(sub), "of_train": len(tr),
            "epochs": 2, "batch": 32, "device": "cpu"}
    opt = torch.optim.AdamW(model.parameters(), lr=3e-5)
    model.train()
    t0 = time.time()
    for ep in range(2):
        rnd.shuffle(sub)
        for i in range(0, len(sub), 32):
            b = sub[i:i + 32]
            enc = tok([r["text"] for r in b], padding=True, truncation=True,
                      max_length=64, return_tensors="pt")
            labels = torch.tensor([1 if r["label"] == "query" else 0 for r in b])
            out = model(**enc, labels=labels)
            out.loss.backward()
            opt.step()
            opt.zero_grad()
            if (i // 32) % 25 == 0:
                print(f"[bert] ep {ep+1}/2 batch {i//32}/250 "
                      f"loss={out.loss.item():.4f} elapsed={time.time()-t0:.0f}s", flush=True)
    info["train_s"] = round(time.time() - t0, 1)
    model.eval()

    def route(t):
        with torch.no_grad():
            enc = tok([t], padding=True, truncation=True, max_length=64,
                      return_tensors="pt")
            p = torch.softmax(model(**enc).logits, dim=1)[0][1].item()
        return {"label": "query" if p >= 0.5 else "command",
                "confidence": round(max(p, 1 - p), 3), "via": "bert"}
    out = summarize("bert", route, tr, ev, low_ev, probe, info)
    out["_model"] = (model, tok)
    torch.save({"state": model.state_dict(), "cfg": model.config.to_dict()},
               "models/bakeoff-bert-ft.pt")
    info["saved"] = "models/bakeoff-bert-ft.pt"
    return out


def _load_ft_bert():
    import torch
    from transformers import BertTokenizer, BertConfig, BertForSequenceClassification
    blob = torch.load("models/bakeoff-bert-ft.pt", map_location="cpu",
                      weights_only=False)
    cfg = BertConfig(**blob["cfg"])
    import glob as _g
    try:
        tok = BertTokenizer.from_pretrained("prajjwal1/bert-tiny",
                                            trust_remote_code=False)
    except Exception:
        from huggingface_hub import snapshot_download
        snap = snapshot_download("prajjwal1/bert-tiny")
        vocab = _g.glob(snap + "/**/vocab.txt", recursive=True)[0]
        tok = BertTokenizer(vocab_file=vocab, do_lower_case=True)
    model = BertForSequenceClassification(cfg)
    model.load_state_dict(blob["state"])
    model.eval()
    return model, tok


def run_onnx8(bert_out, ev, low_ev, probe):
    import torch
    if bert_out is None or bert_out.get("_model") is None:
        # Standalone rerun: load the saved fine-tuned checkpoint from disk.
        bert_out = {"_model": _load_ft_bert()}
    model, tok = bert_out["_model"]
    model.eval()
    onnx_path = "models/bakeoff-bert.onnx"
    q_path = "models/bakeoff-bert-int8.onnx"
    dummy = tok(["hello world"], return_tensors="pt")
    torch.onnx.export(model, (dummy["input_ids"], dummy["attention_mask"]),
                      onnx_path, input_names=["input_ids", "attention_mask"],
                      output_names=["logits"], dynamic_axes={
                          "input_ids": {0: "B", 1: "L"},
                          "attention_mask": {0: "B", 1: "L"},
                          "logits": {0: "B"}}, opset_version=14)
    from onnxruntime.quantization import quantize_dynamic, QuantType
    quantize_dynamic(onnx_path, q_path, weight_type=QuantType.QInt8)
    import onnxruntime as ort
    sess = ort.InferenceSession(q_path,
                                providers=["CPUExecutionProvider"])

    def route(t):
        enc = tok([t], padding=True, truncation=True, max_length=64,
                  return_tensors="np")
        import numpy as np
        logits = sess.run(["logits"], {
            "input_ids": enc["input_ids"].astype(np.int64),
            "attention_mask": enc["attention_mask"].astype(np.int64)})[0][0]
        import math
        p = 1.0 / (1.0 + math.exp(-(logits[1] - logits[0])))
        return {"label": "query" if p >= 0.5 else "command",
                "confidence": round(max(p, 1 - p), 3), "via": "onnx8"}
    info = {"base": "bakeoff bert-tiny", "quant": "onnxruntime dynamic INT8",
            "bytes": os.path.getsize(q_path),
            "fp32_bytes": os.path.getsize(onnx_path)}
    return summarize("onnx8", route, None, ev, low_ev, probe, info)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="data/bakeoff-report.md")
    ap.add_argument("--seed", type=int, default=SEED)
    ap.add_argument("--only", default="")
    ap.add_argument("--eval-file", default=None,
                    help="score on this JSONL instead of the split eval; "
                    "train side is scrubbed of its sessions/texts")
    ap.add_argument("--probe-file", default=None,
                    help="use this JSONL as the command FP probe")
    ap.add_argument("--train-file", action="append", default=[],
                    help="override POOL_FILES as the train pool (repeatable)")
    args = ap.parse_args()

    if args.train_file:
        pool = load_english_binary(args.train_file)
    else:
        pool = load_english_binary(POOL_FILES)
    if args.eval_file:
        from schema import read_jsonl as _rq
        ev = [r for r in _rq(args.eval_file) if r["label"] in BINARY]
        ev_keys = {(str(r.get("source")), str(r.get("session") or r["text"]))
                   for r in ev}
        ev_texts = {r["text"] for r in ev}
        tr = [r for r in pool
              if (str(r.get("source")), str(r.get("session") or r["text"]))
              not in ev_keys and r["text"] not in ev_texts]
    else:
        tr, ev = deterministic_split(pool, eval_frac=0.2, seed=args.seed)
    classical_tr = tr
    from baseline import train_router
    classical = train_router(classical_tr)
    low_ev = [r for r in ev
              if classical.route(r["text"])["confidence"] < LOW_THRESH]
    if args.probe_file:
        from schema import read_jsonl as _rp
        probe = [r for r in _rp(args.probe_file) if r["label"] in BINARY]
    else:
        probe = fp_probe_sample(ev, seed=args.seed)
    print(f"pool={len(pool)} train={len(tr)} eval={len(ev)} "
          f"lowband={len(low_ev)} probe={len(probe)}", flush=True)
    print(f"classical: {json.dumps(evaluate(classical.route, ev))}",
          flush=True)

    only = {s.strip() for s in args.only.split(",") if s.strip()}
    results, errors = {}, {}

    def do(name, fn, *a):
        if only and name not in only:
            return None
        try:
            r = fn(*a)
            obj = r.pop("_model", None) or r.pop("_net", None)
            results[name] = r
            return obj
        except Exception as e:  # noqa: BLE001 - record, never fatal
            errors[name] = traceback.format_exc(limit=3)
            print(f"[{name}] FAILED: {e}", flush=True)
            return None

    from tinylm import train_tinylm as _ttl

    def do_hashlr():
        ep = max(2, 600000 // max(1, len(tr)))
        tiny, tinfo = _ttl(tr, seed=args.seed, epochs=ep)
        return summarize("hashLR", tiny.route, tr, ev, low_ev, probe, tinfo)

    do("hashLR", do_hashlr)
    do("skl_lr", run_skl, tr, ev, low_ev, probe, "lr")
    do("skl_svc", run_skl, tr, ev, low_ev, probe, "svc")
    do("cnn", run_cnn, tr, ev, low_ev, probe)
    bert_obj = None
    if not only or "bert" in only:
        try:
            bout = run_bert(tr, ev, low_ev, probe)
            bert_obj = bout.pop("_model", None)
            results["bert"] = bout
        except Exception as e:  # noqa: BLE001
            errors["bert"] = traceback.format_exc(limit=3)
            print(f"[bert] FAILED: {e}", flush=True)
    if (not only or "onnx8" in only) and bert_obj is not None:
        try:
            results["onnx8"] = run_onnx8({"_model": bert_obj},
                                         ev, low_ev, probe)
        except Exception:  # noqa: BLE001
            errors["onnx8"] = traceback.format_exc(limit=3)
            print("[onnx8] FAILED", flush=True)
    elif not only or "onnx8" in only:
        errors.setdefault("onnx8", "blocked: bert fine-tune did not produce "
                          "exportable objects (see bert error)")

    serializable = {k: v for k, v in results.items()}
    # --only reruns merge into the existing report instead of clobbering it.
    if args.only:
        try:
            with open(args.out + ".json") as f:
                prev = json.load(f)
            n_prev = len(prev.get("results", {}))
            for k, v in prev.get("results", {}).items():
                serializable.setdefault(k, v)
            for k, v in prev.get("errors", {}).items():
                if k not in results:
                    errors.setdefault(k, v)
            print(f"[merge] kept {n_prev} previous models, "
                  f"total {len(serializable)}", flush=True)
            import shutil
            shutil.copy(args.out + ".json", args.out + ".json.prev")
        except (OSError, ValueError) as e:
            print(f"[merge] skipped ({e})", flush=True)
    with open(args.out + ".json", "w") as f:
        json.dump({"seed": args.seed, "pool_n": len(pool),
                   "train_n": len(tr), "eval_n": len(ev),
                   "lowband_n": len(low_ev),
                   "results": serializable, "errors": errors}, f, indent=2)

    L = ["# ash bake-off report (override 3, expanded corpus)", "",
         f"- pool={len(pool)} train={len(tr)} eval={len(ev)} "
         f"lowband(n, classical conf<0.95)={len(low_ev)} probe={len(probe)} "
         f"(held-out command sessions, seed {args.seed})",
         "- p99 unit: ms/line on this machine, batch=1. Hard gate: p99 < 50.",
         ""]
    L.append("| model | eval acc | eval FP | eval FN | low acc | low FP | "
             "probe FP | p50 | p99 | train |")
    L.append("|---|---|---|---|---|---|---|---|---|---|")
    for name, r in serializable.items():
        e, l, fp, la = r["eval"], r["lowband"], r["fp_probe"], r["latency"]
        L.append(f"| {name} | {e['accuracy']} | {e['fp_rate']} | {e['fn_rate']} | "
                 f"{l['accuracy']} | {l['fp_rate']} | {fp['fp_rate']} | "
                 f"{la['p50_ms']} | {la['p99_ms']} | {r['train']} |")
    if errors:
        L += ["", "## blocked / failed (recorded, not hidden)"]
        for k, v in errors.items():
            L.append(f"- {k}: {str(v)[:500]}")
    L.append("")
    with open(args.out, "w") as f:
        f.write("\n".join(L) + "\n")
    print(f"report -> {args.out} + {args.out}.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
