"""Baseline router: rules first, Naive-Bayes second. Stdlib only.

Pipeline per line:
  1. Sigils: leading '? ' -> query, '! ' -> command (confidence 1.0).
  2. Shell-shape rules -> command (pipe, redirect, && || ;, glob, $(), ``,
     assignment prefix, leading sudo/env, flag tokens, ~/ or / paths, known
     command in first position).
  3. Fallback: multinomial Naive Bayes over word unigrams (char-3-grams for
     OOV robustness are folded in as extra tokens), trained on labeled JSONL.

Usage:
  python3 src/baseline.py --train data/synthetic_seed.jsonl --eval-split 0.25
  python3 src/baseline.py --train data/synthetic_seed.jsonl --predict "how do I undo last commit"
"""
import argparse
import json
import math
import os
import random
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from schema import read_jsonl  # noqa: E402

KNOWN_CMDS = """git docker kubectl sudo apt dnf yum brew npm node python3 python pip
pipx cargo go rustc gcc make cmake ls cd cp mv rm mkdir rmdir touch cat head tail
less more grep rg fd find awk sed jq yq curl wget ssh scp rsync tmux vim nvim nano
code claude gh glab stow systemctl journalctl dmesg ps kill top htop df du mount
tar zip unzip chmod chown export alias unalias source echo printf test true false
pwd whoami hostname env history fc jobs bg fg trap terraform ansible ffmpeg convert
podman just task make conda mamba sqlite3 psql mysql redis-cli ffmpeg ffprobe""".split()

_SHAPE_RES = [
    re.compile(r"[|<>]"),                       # pipes / redirects
    re.compile(r"(&&|\|\||;)\s*\S"),            # chains
    re.compile(r"[\*\?\[\]\{\}~]"),             # globs/brace/tilde
    re.compile(r"\$\(|\$\{|`"),                 # substitution
    re.compile(r"^\s*[A-Za-z_][A-Za-z0-9_]*="),  # VAR=...
    re.compile(r"(^|\s)(sudo|env|nohup|time|watch|xargs)\s"),
    re.compile(r"(^|\s)-[A-Za-z]{1,3}\b"),      # -rf, -la
    re.compile(r"(^|\s)--[a-z][a-z-]*\b"),      # --force
    re.compile(r"(^|\s)(~/|/|\./|\.\./)"),      # paths
    re.compile(r"\\$"),                          # continuation
]
_Q_HINT = re.compile(r"^(how|what|why|where|when|which|who|can you|could you|please|explain|show me|help)\b", re.I)


def tokenize(text: str) -> list:
    words = re.findall(r"[a-z']+", text.lower())
    grams = []
    for w in words:
        if len(w) >= 5:
            grams.extend("g:" + w[i:i + 3] for i in range(len(w) - 2))
    return ["w:" + w for w in words] + grams


def rule_label(text: str):
    s = text.strip()
    if s.startswith("?"):
        return ("query", 1.0, "sigil-?")
    if s.startswith("!"):
        return ("command", 1.0, "sigil-!")
    first_raw = s.split()[0] if s.split() else ""
    first = first_raw.lower()
    # Unix commands are case-sensitive: only fire on the exact lowercase form,
    # so NL like "SSH into the pi and reboot it" falls through to the model.
    if first_raw in KNOWN_CMDS:
        return ("command", 0.99, f"known-cmd:{first}")
    for rx in _SHAPE_RES:
        if rx.search(s):
            return ("command", 0.95, "shell-shape")
    if len(s.split()) >= 4 and _Q_HINT.search(s) and not re.search(r"[|<>$`]", s):
        return ("query", 0.85, "nl-hint")
    return None


class NB:
    def __init__(self, alpha=0.5):
        self.alpha = alpha
        self.logprior = {}
        self.loglik = {}
        self.vocab = set()
        self.classes = ("command", "query")

    def train(self, items):
        # items: [(tokens, label)] with label in command/query (mixed -> query-ish? no: skip mixed)
        counts = {c: {} for c in self.classes}
        docs = {c: 0 for c in self.classes}
        for toks, y in items:
            if y not in self.classes:
                continue
            docs[y] += 1
            for t in toks:
                self.vocab.add(t)
                counts[y][t] = counts[y].get(t, 0) + 1
        total = sum(docs.values()) or 1
        V = len(self.vocab) or 1
        for c in self.classes:
            self.logprior[c] = math.log((docs[c] or 1e-9) / total)
            denom = sum(counts[c].values()) + self.alpha * V
            self.loglik[c] = {t: math.log((counts[c].get(t, 0) + self.alpha) / denom)
                              for t in self.vocab}
            self.loglik[c]["<UNK>"] = math.log(self.alpha / denom)

    def predict(self, toks):
        scores = {}
        for c in self.classes:
            ll = self.loglik[c]
            s = self.logprior[c] + sum(ll.get(t, ll["<UNK>"]) for t in toks)
            scores[c] = s
        # softmax for confidence
        m = max(scores.values())
        ex = {c: math.exp(v - m) for c, v in scores.items()}
        z = sum(ex.values())
        best = max(scores, key=scores.get)
        return best, ex[best] / z


class Router:
    def __init__(self, nb: NB):
        self.nb = nb

    def route(self, text: str):
        r = rule_label(text)
        if r:
            return {"label": r[0], "confidence": r[1], "via": r[2]}
        lab, conf = self.nb.predict(tokenize(text))
        return {"label": lab, "confidence": round(conf, 3), "via": "nb"}


def train_router(recs) -> Router:
    items = [(tokenize(r["text"]), r["label"]) for r in recs if r["label"] in ("command", "query")]
    nb = NB()
    nb.train(items)
    return Router(nb)


def evaluate(router: Router, recs) -> dict:
    n = fp = fn = 0
    tot_cmd = tot_q = 0
    for r in recs:
        if r["label"] not in ("command", "query"):
            continue
        out = router.route(r["text"])["label"]
        n += 1
        if r["label"] == "command":
            tot_cmd += 1
            if out == "query":
                fp += 1
        else:
            tot_q += 1
            if out == "command":
                fn += 1
    acc = (n - fp - fn) / n if n else 0.0
    return {"n": n, "accuracy": round(acc, 4),
            "fp_rate": round(fp / tot_cmd, 4) if tot_cmd else 0.0,
            "fn_rate": round(fn / tot_q, 4) if tot_q else 0.0,
            "fp": fp, "fn": fn}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--train", action="append",
                    default=["data/synthetic_seed.jsonl"])
    ap.add_argument("--eval-split", type=float, default=0.25)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--model-out", default="models/router-v0.json")
    ap.add_argument("--predict", default=None)
    args = ap.parse_args()

    from schema import split_disjoint  # noqa: E402
    recs = []
    for p in args.train:
        recs += [r for r in read_jsonl(p) if r["label"] in ("command", "query")]
    # Session/source-disjoint split: no session (or text, for legacy records
    # without a session key) lands on both sides.
    tr, ev = split_disjoint(recs, eval_frac=args.eval_split, seed=args.seed)
    router = train_router(tr)
    rep = evaluate(router, ev)
    rep.update({"train_n": len(tr), "eval_n": len(ev), "train_file": args.train})

    os.makedirs(os.path.dirname(args.model_out) or ".", exist_ok=True)
    with open(args.model_out, "w", encoding="utf-8") as f:
        json.dump({"logprior": router.nb.logprior, "loglik": router.nb.loglik,
                   "classes": list(router.nb.classes)}, f)

    print(json.dumps(rep, indent=2))
    print(f"model -> {args.model_out} "
          f"({os.path.getsize(args.model_out)} bytes, vocab={len(router.nb.vocab)})")
    if rep["n"] and (rep["accuracy"] < 0.9 or rep["fp_rate"] > 0.1):
        print("WARN: weak on this tiny split — expected until real labeled data lands.",
              file=sys.stderr)
    if args.predict:
        print(json.dumps({"text": args.predict, **router.route(args.predict)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
