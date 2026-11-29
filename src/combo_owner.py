#!/usr/bin/env python3
"""Full-roster, all-subset router comparison on the corrected owner-prompt split.

Trains every family (classical, tiny, hybrid, skl_lr, skl_svc, cnn, bert, onnx8),
cache their per-text decisions, then scores every non-empty subset with OR voting.
Gate: FP <= 0.5% on both the eval side and the 2,188-line command probe.
Rank feasible subsets by honest-slice recall, then overall recall, then simplicity.
"""
import itertools
import glob
import random
import json
import math
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import eval_v2_owner as E  # noqa: E402
import bakeoff as B  # noqa: E402
from baseline import train_router  # noqa: E402
from tinylm import (LOW_THRESH, TINY_THRESH, featurize, hybrid_route,  # noqa: E402
                    train_tinylm)

ROOT = Path(__file__).resolve().parent.parent
REPORT = ROOT / "data" / "owner-combo-report.md"
BUDGET = 0.005


def metrics(pred, recs, honest_only=False):
    fp = fn = nc = nq = 0
    for r, p in zip(recs, pred):
        if honest_only and r.get("source") == "public-squad":
            continue
        if r["label"] == "command":
            nc += 1
            fp += bool(p)
        elif r["label"] == "query":
            nq += 1
            fn += not p
    return {
        "n": nc + nq,
        "fp": fp, "fp_rate": round(fp / nc, 4) if nc else 0.0,
        "fn": fn, "fn_rate": round(fn / nq, 4) if nq else 0.0,
        "recall": round(1 - fn / nq, 4) if nq else 0.0,
    }


def main():
    t0 = time.time()
    ev, probe, train, prov = E.build_eval(seed=E.SEED)
    print(f"eval {len(ev)} probe {len(probe)} train {len(train)} "
          f"(query {sum(1 for r in train if r['label']=='query')})", flush=True)
    honest = [r for r in ev if r.get("source") != "public-squad"]

    classical = train_router(train)
    epochs = max(2, 600000 // max(1, len(train)))
    tiny, _ = train_tinylm(train, seed=E.SEED, epochs=epochs)

    # sklearn families (same training configuration as bakeoff.run_skl)
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.svm import LinearSVC
    texts = [r["text"] for r in train]
    y = [1 if r["label"] == "query" else 0 for r in train]
    vec = TfidfVectorizer(analyzer="word", ngram_range=(1, 2),
                          max_features=60000, sublinear_tf=True)
    X = vec.fit_transform(texts)
    lr = LogisticRegression(class_weight="balanced", max_iter=200, C=1.0, n_jobs=1).fit(X, y)
    svc = LinearSVC(class_weight="balanced", C=0.5, max_iter=2000).fit(X, y)

    # char CNN (same architecture/config as bakeoff.run_cnn)
    import torch
    from torch import nn
    torch.manual_seed(E.SEED)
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
    Xt = torch.tensor([enc(r["text"]) for r in train])
    Yt = torch.tensor(y)
    net.train()
    for _ in range(2):
        perm = torch.randperm(len(Xt))
        for i in range(0, len(Xt), 512):
            b = perm[i:i + 512]
            opt.zero_grad()
            lossf(net(Xt[b]), Yt[b]).backward()
            opt.step()
    net.eval()
    print("trained classical/tiny/skl/cnn", flush=True)

    # BERT fine-tune from the LOCAL cached snapshot (no HuggingFace network calls).
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    from transformers import BertTokenizer, BertConfig, BertForSequenceClassification
    snap = sorted(glob.glob(str(Path.home()/".cache/huggingface/hub/models--prajjwal1--bert-tiny/snapshots/*")))[-1]
    tok = BertTokenizer(vocab_file=snap + "/vocab.txt", do_lower_case=True)
    cfg = BertConfig(**json.load(open(snap + "/config.json")), num_labels=2)
    bert_model = BertForSequenceClassification.from_pretrained(snap, config=cfg)
    rndb = random.Random(E.SEED)
    q = [r for r in train if r["label"] == "query"]
    c = [r for r in train if r["label"] == "command"]
    rndb.shuffle(q); rndb.shuffle(c)
    sub = q[:4000] + c[:4000]; rndb.shuffle(sub)
    bopt = torch.optim.AdamW(bert_model.parameters(), lr=3e-5)
    bert_model.train()
    tb = time.time()
    for ep in range(2):
        rndb.shuffle(sub)
        for i in range(0, len(sub), 32):
            batch = sub[i:i+32]
            e = tok([r["text"] for r in batch], padding=True, truncation=True,
                    max_length=64, return_tensors="pt")
            labels = torch.tensor([1 if r["label"] == "query" else 0 for r in batch])
            out = bert_model(**e, labels=labels)
            out.loss.backward(); bopt.step(); bopt.zero_grad()
            if (i // 32) % 25 == 0:
                print(f"[bert] ep {ep+1}/2 batch {i//32}/250 loss={out.loss.item():.4f} "
                      f"elapsed={time.time()-tb:.0f}s", flush=True)
    print(f"[bert] fine-tune done in {time.time()-tb:.0f}s", flush=True)
    torch.save({"state": bert_model.state_dict(), "cfg": bert_model.config.to_dict()},
               str(ROOT / "models" / "bakeoff-bert-ft.pt"))
    bert_model.eval()
    bert_out = {"_model": (bert_model, tok)}
    onnx8 = B.run_onnx8(bert_out, ev, [], probe)
    print("trained bert + onnx8", flush=True)

    import onnxruntime as ort
    import numpy as np
    ort_sess = ort.InferenceSession(str(ROOT / "models" / "bakeoff-bert-int8.onnx"),
                                    providers=["CPUExecutionProvider"])

    def route_skl(t, clf):
        d = clf.decision_function(vec.transform([t]))[0]
        return d >= 0
    def route_cnn(t):
        with torch.no_grad():
            return torch.softmax(net(torch.tensor([enc(t)])), dim=1)[0][1].item() >= 0.5
    def route_bert(t):
        with torch.no_grad():
            e = tok([t], padding=True, truncation=True, max_length=64, return_tensors="pt")
            p = torch.softmax(bert_model(**e).logits, dim=1)[0][1].item()
        return p >= 0.5
    def route_onnx(t):
        e = tok([t], padding=True, truncation=True, max_length=64, return_tensors="np")
        logits = ort_sess.run(["logits"], {
            "input_ids": e["input_ids"].astype(np.int64),
            "attention_mask": e["attention_mask"].astype(np.int64)})[0][0]
        return 1 / (1 + math.exp(-(logits[1] - logits[0]))) >= 0.5

    routes = {
        "classical": lambda t: classical.route(t)["label"] == "query",
        "tiny": lambda t: tiny.predict(t)[0] == "query",
        "hybrid": lambda t: hybrid_route(classical, tiny, t)["label"] == "query",
        "skl_lr": lambda t: route_skl(t, lr),
        "skl_svc": lambda t: route_skl(t, svc),
        "cnn": route_cnn,
        "bert": route_bert,
        "onnx8": route_onnx,
    }
    names = list(routes)
    cache = {}
    def pred(name, text):
        key = (name, text)
        if key not in cache:
            cache[key] = bool(routes[name](text))
        return cache[key]

    ev_pred = {n: [pred(n, r["text"]) for r in ev] for n in names}
    pr_pred = {n: [pred(n, r["text"]) for r in probe] for n in names}
    print("cached decisions; enumerating subsets", flush=True)

    rows = []
    for size in range(1, len(names) + 1):
        for subset in itertools.combinations(names, size):
            ep = [any(ev_pred[n][i] for n in subset) for i in range(len(ev))]
            pp = [any(pr_pred[n][i] for n in subset) for i in range(len(probe))]
            m = metrics(ep, ev)
            h_idx = [i for i, r in enumerate(ev) if r.get("source") != "public-squad"]
            h_pred = [ep[i] for i in h_idx]
            mh = metrics(h_pred, honest)
            mp = metrics(pp, probe)
            feasible = m["fp_rate"] <= BUDGET and mp["fp_rate"] <= BUDGET
            rows.append({"models": list(subset), "feasible": feasible,
                         "eval": m, "honest": mh, "probe": mp})
    feasible = [r for r in rows if r["feasible"]]
    feasible.sort(key=lambda r: (-r["honest"]["recall"], -r["eval"]["recall"], len(r["models"])))
    best = feasible[0] if feasible else None
    print("BEST", json.dumps(best, indent=2) if best else "none feasible", flush=True)

    L = ["# Full-roster all-subset comparison — owner-prompt split", "",
         f"Train {len(train)} lines ({sum(1 for r in train if r['label']=='query')} query); "
         f"eval {len(ev)}; probe {len(probe)}; honest queries {sum(1 for r in honest if r['label']=='query')}.",
         "", "Gate: FP <= 0.5% on eval AND probe. OR voting. Ranked by honest recall.", "",
         "## Best feasible combination", ""]
    if best:
        L.append(f"- **{', '.join(best['models'])}**")
        L.append(f"- eval: acc {1-best['eval']['fp_rate']-best['eval']['fn_rate']:.4f}, "
                 f"FP {best['eval']['fp_rate']}, FN {best['eval']['fn_rate']}")
        L.append(f"- honest: recall **{best['honest']['recall']}**, FN {best['honest']['fn_rate']}")
        L.append(f"- probe FP {best['probe']['fp_rate']}")
    else:
        L.append("No subset met the FP gate.")
    L += ["", "## Top 15 feasible subsets", "",
          "| models | eval FP | eval recall | honest recall | probe FP |",
          "|---|---:|---:|---:|---:|"]
    for r in feasible[:15]:
        L.append(f"| {', '.join(r['models'])} | {r['eval']['fp_rate']} | "
                 f"{r['eval']['recall']} | {r['honest']['recall']} | {r['probe']['fp_rate']} |")
    L += ["", "## Individual families", "",
          "| family | eval FP | eval recall | honest recall | probe FP |",
          "|---|---:|---:|---:|---:|"]
    for n in names:
        r = next(x for x in rows if x["models"] == [n])
        L.append(f"| {n} | {r['eval']['fp_rate']} | {r['eval']['recall']} | "
                 f"{r['honest']['recall']} | {r['probe']['fp_rate']} |")
    L += ["", f"Total subsets: {len(rows)}; feasible: {len(feasible)}. "
              f"Runtime {time.time()-t0:.0f}s. No merge."]
    REPORT.write_text("\n".join(L) + "\n")
    print(f"report -> {REPORT}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
