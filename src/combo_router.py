#!/usr/bin/env python3
"""Shippable router: OR of hybrid (classical+tiny) and char-CNN.

Chosen by the full-roster all-subset sweep in `src/combo_owner.py`: the only
small combination under the 0.5% FP gate with the best honest-slice recall.
BERT/ONNX8 completed but predict command for everything and add nothing.
"""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import eval_v2_owner as E  # noqa: E402
from baseline import train_router  # noqa: E402
from tinylm import hybrid_route, train_tinylm  # noqa: E402
from combo_owner import metrics  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def main():
    ev, probe, train, _ = E.build_eval(seed=E.SEED)
    classical = train_router(train)
    epochs = max(2, 600000 // max(1, len(train)))
    tiny, _ = train_tinylm(train, seed=E.SEED, epochs=epochs)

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
    X = torch.tensor([enc(r["text"]) for r in train])
    Y = torch.tensor([1 if r["label"] == "query" else 0 for r in train])
    net.train()
    for _ in range(2):
        perm = torch.randperm(len(X))
        for i in range(0, len(X), 512):
            b = perm[i:i+512]
            opt.zero_grad()
            lossf(net(X[b]), Y[b]).backward()
            opt.step()
    net.eval()

    (ROOT / "models").mkdir(exist_ok=True)
    with open(ROOT / "models" / "owner-combo-meta.json", "w") as f:
        json.dump({"choice": ["hybrid", "cnn"], "train_n": len(train),
                   "train_query": sum(1 for r in train if r["label"] == "query"),
                   "seed": E.SEED}, f, indent=2)
    with open(ROOT / "models" / "owner-tinylm.json", "w") as f:
        json.dump(tiny.to_dict(), f)
    torch.save(net.state_dict(), ROOT / "models" / "owner-cnn.pt")

    def route(t):
        h = hybrid_route(classical, tiny, t)["label"] == "query"
        with torch.no_grad():
            c = torch.softmax(net(torch.tensor([enc(t)])), dim=1)[0][1].item() >= 0.5
        return {"label": "query" if (h or c) else "command", "via": "hybrid+cnn"}

    ev_pred = [route(r["text"])["label"] == "query" for r in ev]
    pr_pred = [route(r["text"])["label"] == "query" for r in probe]
    honest = [r for r in ev if r.get("source") != "public-squad"]
    h_pred = [route(r["text"])["label"] == "query" for r in honest]
    print("eval", json.dumps(metrics(ev_pred, ev)))
    print("honest", json.dumps(metrics(h_pred, honest)))
    print("probe", json.dumps(metrics(pr_pred, probe)))
    with open(ROOT / "data" / "owner-combo-shipped.md", "w") as f:
        f.write("# Shipped owner combo (hybrid + CNN)\n\n")
        f.write(f"- eval: {json.dumps(metrics(ev_pred, ev))}\n")
        f.write(f"- honest: {json.dumps(metrics(h_pred, honest))}\n")
        f.write(f"- probe: {json.dumps(metrics(pr_pred, probe))}\n")
        f.write("- artifacts: `models/owner-combo-meta.json`, `models/owner-tinylm.json`, "
                "`models/owner-cnn.pt`\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
