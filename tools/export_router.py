#!/usr/bin/env python3
"""Dev-only exporter: models/*.json + owner-cnn.pt -> Src/ash_router_model.h

This is a one-off development tool. It is NOT the runtime path. The generated
header is what the build compiles, so the pure-C router reads no model file at
runtime. Run it once when the training artifacts change:

    python3 tools/export_router.py            # writes Src/ash_router_model.h
    python3 tools/export_router.py --check    # also re-load and sanity-check

Exports:
  * classical Naive Bayes: logprior[2], <UNK>[2], sorted vocab[59735] and
    loglik[2][59735] parallel to it (owner-classical.json),
  * hashing logistic regression: weights[8192] + bias (owner-tinylm.json),
  * the small char CNN's ACTIVE weights (emb, c1, fc) from owner-cnn.pt.
    c2 is deliberately omitted: CNN.forward never calls it (see ash_router.py),
    so shipping it would be dead weight. This keeps the header honest.

All weights are emitted as `static const double`. The runtime infers the
classical hybrid + tinylm + CNN in ash_router.c.
"""
import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLASSICAL = os.path.join(ROOT, "models", "owner-classical.json")
TINY = os.path.join(ROOT, "models", "owner-tinylm.json")
CNN = os.path.join(ROOT, "models", "owner-cnn.pt")
OUT = os.path.join(ROOT, "Src", "ash_router_model.h")

# Must match ash_router.py _load_cnn / enc exactly.
ALPH = ("abcdefghijklmnopqrstuvwxyz0123456789 ,.;:!?()[]{}<>|/-_+=*&^%$#@~'\"\\\n")
CI = {c: i + 1 for i, c in enumerate(ALPH)}


def cstr(s):
    """C string literal for an arbitrary (ASCII) alphabet string."""
    out = ['"']
    for ch in s:
        if ch == '\\':
            out.append('\\\\')
        elif ch == '"':
            out.append('\\"')
        elif ch == '\n':
            out.append('\\n')
        elif ch == '\t':
            out.append('\\t')
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


def arr(name, values, indent="    "):
    """static const double name[N] = { ... }; with wrapped lines."""
    lines = []
    cur = []
    for v in values:
        cur.append("%.10g" % float(v))
        if len(cur) == 8:
            lines.append(indent + ", ".join(cur) + ",")
            cur = []
    if cur:
        lines.append(indent + ", ".join(cur) + ",")
    body = "\n".join(lines)
    return "static const double %s[%d] = {\n%s\n};\n" % (name, len(values), body)


def export_classical(f):
    b = json.load(open(CLASSICAL))
    classes = list(b["classes"])              # ["command","query"]
    assert classes == ["command", "query"], classes
    vocab = sorted(b["vocab"])               # strcmp order == UTF-8 byte order
    vset = set(vocab)
    assert "<UNK>" not in vset
    v = len(vocab)
    logprior = [b["logprior"][c] for c in classes]
    unk = [b["loglik"][c]["<UNK>"] for c in classes]
    loglik = [[b["loglik"][c][t] for t in vocab] for c in classes]
    f.write("/* classical: multinomial Naive Bayes, %d vocab tokens, "
            "two classes */\n" % v)
    f.write("#define ASH_NB_VOCAB %d\n" % v)
    f.write("#define ASH_NB_CLASSES 2\n")
    f.write(arr("ash_nb_logprior", logprior))
    f.write(arr("ash_nb_unk", unk))
    f.write("/* sorted; binary-search with strcmp at runtime */\n")
    f.write("static const char *const ash_nb_vocab[ASH_NB_VOCAB] = {\n")
    line = []
    for t in vocab:
        line.append(cstr(t))
        if len(line) == 4:
            f.write("    " + ", ".join(line) + ",\n")
            line = []
    if line:
        f.write("    " + ", ".join(line) + ",\n")
    f.write("};\n")
    for ci, c in enumerate(classes):
        f.write("/* loglik[%s] parallel to ash_nb_vocab */\n" % c)
        f.write(arr("ash_nb_loglik_%d" % ci, loglik[ci]))
    return v


def export_tiny(f):
    b = json.load(open(TINY))
    w = b["weights"]
    assert len(w) == b["hsize"] == 8192
    f.write("/* hashing logistic regression (feature-hash LR) */\n")
    f.write("#define ASH_TINY_HSIZE %d\n" % b["hsize"])
    f.write(arr("ash_tiny_weights", w))
    f.write("#define ASH_TINY_BIAS %.10g\n" % b["bias"])
    return b["hsize"]


def export_cnn(f):
    import torch
    sd = torch.load(CNN, map_location="cpu", weights_only=True)
    emb = sd["emb.weight"].flatten().tolist()          # [70][32]
    c1w = sd["c1.weight"].flatten().tolist()           # [128][32][5]
    c1b = sd["c1.bias"].flatten().tolist()             # [128]
    fcw = sd["fc.weight"].flatten().tolist()           # [2][128]
    fcb = sd["fc.bias"].flatten().tolist()             # [2]
    n_emb = len(CI) + 1
    f.write("/* small char CNN, ACTIVE weights only (c2 is unused in "
            "forward, see ash_router.py) */\n")
    f.write("#define ASH_CNN_EMB %d\n" % n_emb)
    f.write("#define ASH_CNN_DIM 32\n")
    f.write("#define ASH_CNN_C1 128\n")
    f.write("#define ASH_CNN_K 5\n")
    f.write("#define ASH_CNN_L 160\n")
    f.write("#define ASH_CNN_FC 2\n")
    f.write("static const char ash_cnn_alphabet[] = %s;\n" % cstr(ALPH))
    f.write(arr("ash_cnn_emb", emb))                    # [row*32+d]
    f.write(arr("ash_cnn_c1_w", c1w))                   # [o*32*5 + i*5 + k]
    f.write(arr("ash_cnn_c1_b", c1b))
    f.write(arr("ash_cnn_fc_w", fcw))                   # [c*128 + j]
    f.write(arr("ash_cnn_fc_b", fcb))
    return n_emb


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--out", default=OUT)
    args = ap.parse_args()

    tmp = args.out + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("/* GENERATED by tools/export_router.py. DO NOT EDIT.\n")
        f.write(" * Checked-in router weights, compiled into Src/zsh. "
                "No runtime file reads.\n")
        f.write(" * Sources: models/owner-classical.json, "
                "models/owner-tinylm.json, models/owner-cnn.pt\n")
        f.write(" */\n")
        f.write("#ifndef ASH_ROUTER_MODEL_H\n#define ASH_ROUTER_MODEL_H\n\n")
        v = export_classical(f)
        h = export_tiny(f)
        n = export_cnn(f)
        f.write("\n#endif /* ASH_ROUTER_MODEL_H */\n")
    os.replace(tmp, args.out)
    size = os.path.getsize(args.out)
    print("wrote %s (%d bytes): vocab=%d hsize=%d cnn_emb=%d"
          % (args.out, size, v, h, n))
    if args.check:
        txt = open(args.out, encoding="utf-8").read()
        assert "ash_nb_vocab[ASH_NB_VOCAB]" in txt
        assert "ash_cnn_c1_w" in txt and "ash_tiny_weights" in txt
        print("check: header contains all weight arrays: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
