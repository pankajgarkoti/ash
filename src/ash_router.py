#!/usr/bin/env python3
"""ash router daemon: one model load, many local decisions over a Unix socket.

Phase 1 policy: report the route. It never routes around the shell and never
starts an agent. The shell layer decides what to do with the decision later.
"""
import argparse
import json
import os
import socketserver
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from baseline import NB, Router  # noqa: E402
from tinylm import TinyLM, hybrid_route  # noqa: E402

DEFAULT_SOCKET = os.environ.get(
    "ASH_ROUTER_SOCKET",
    str(Path(os.environ.get("XDG_RUNTIME_DIR", "/tmp")) / f"ash-router-{os.getuid()}.sock"))


def _load_classical():
    blob = json.load(open(ROOT / "models" / "owner-classical.json"))
    nb = NB(alpha=blob["alpha"])
    nb.logprior = blob["logprior"]
    nb.loglik = blob["loglik"]
    nb.vocab = set(blob["vocab"])
    nb.classes = tuple(blob["classes"])
    return Router(nb)


def _load_tiny():
    return TinyLM.from_dict(json.load(open(ROOT / "models" / "owner-tinylm.json")))


def _load_cnn():
    import torch
    from torch import nn
    ALPH = "abcdefghijklmnopqrstuvwxyz0123456789 ,.;:!?()[]{}<>|/-_+=*&^%$#@~'\"\\\n"
    ci = {c: i + 1 for i, c in enumerate(ALPH)}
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
    net.load_state_dict(torch.load(ROOT / "models" / "owner-cnn.pt",
                                   map_location="cpu", weights_only=True))
    net.eval()
    def enc(t, L=160):
        v = [ci.get(c.lower(), 0) for c in t[:L]]
        return v + [0] * (L - len(v))
    def route(t):
        with torch.no_grad():
            p = torch.softmax(net(torch.tensor([enc(t)])), dim=1)[0][1].item()
        return {"label": "query" if p >= 0.5 else "command",
                "confidence": round(max(p, 1 - p), 3), "via": "cnn"}
    return route


class RouterState:
    def __init__(self):
        self.classical = _load_classical()
        self.tiny = _load_tiny()
        self.cnn = _load_cnn()

    def route(self, text):
        h = hybrid_route(self.classical, self.tiny, text)
        if self.cnn(text)["label"] == "query":
            return {"label": "query", "confidence": h["confidence"],
                    "via": "hybrid+cnn", "hybrid": h["label"],
                    "cnn": "query"}
        return {"label": h["label"], "confidence": h["confidence"],
                "via": "hybrid+cnn", "hybrid": h["label"], "cnn": "command"}


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        state = self.server.state
        for raw in self.rfile:
            try:
                req = json.loads(raw)
                text = req.get("text", "")
                reply = {"ok": True, **state.route(text)}
            except Exception as exc:  # noqa: BLE001
                reply = {"ok": False, "error": str(exc)[:200]}
            self.wfile.write((json.dumps(reply) + "\n").encode())
            self.wfile.flush()


class Server(socketserver.UnixStreamServer):
    allow_reuse_address = True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--serve", action="store_true")
    ap.add_argument("--socket", default=DEFAULT_SOCKET)
    ap.add_argument("--text", help="one-shot route (no daemon)")
    args = ap.parse_args()

    if args.text is not None:
        print(json.dumps(RouterState().route(args.text)))
        return 0
    if not args.serve:
        ap.error("need --serve or --text")

    p = Path(args.socket)
    p.parent.mkdir(parents=True, exist_ok=True)
    if p.exists():
        p.unlink()
    srv = Server(str(p), Handler)
    os.chmod(str(p), 0o600)  # Unix socket inherits umask (0755) without this.
    srv.state = RouterState()
    print(f"ash-router listening on {p}", flush=True)
    srv.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
