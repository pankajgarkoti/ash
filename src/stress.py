"""Agent-driven stress campaign harness (local, deterministic, no execution).

Replays labeled corpora through the router and reports FP/FN, calibration,
and ambiguous cases. NOTHING is executed: every line is only fed to
Router.route() as a string. There are no model calls, no subprocesses, no
network access.

Simulated campaign: `--hours 24 --rate 5000` means a SIMULATED 24h at
5000 lines/hour (120,000 scored lines), completed in seconds/minutes locally
by deterministically cycling the corpus with a fixed seed. It is NOT a
wall-clock 24h run.

Leakage control: the router trains ONLY on --train files. Eval corpora come
from disjoint sources/sessions (agent tool-call commands, voice queries,
adversarial hard cases), so no eval session is ever trained on. Per-source
and per-session breakdowns expose cluster effects.

Usage:
  python3 src/stress.py --hours 24 --rate 5000
  python3 src/stress.py --hours 1 --rate 1000 --seed 7 --report data/stress-report.md
"""
import argparse
import json
import os
import random
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from baseline import train_router  # noqa: E402
from schema import read_jsonl  # noqa: E402
from schema import split_disjoint  # noqa: E402

BUCKETS = [(0.0, 0.6, "low<0.6"), (0.6, 0.8, "mid0.6-0.8"),
           (0.8, 0.95, "high0.8-0.95"), (0.95, 1.01, "vhigh>=0.95")]


def load_eval(paths):
    recs = []
    for p in paths:
        for r in read_jsonl(p):
            d = dict(r)
            d["_file"] = os.path.basename(p)
            recs.append(d)
    return recs


def score(router, recs):
    """Route every line once. No execution: strings only."""
    rows = []
    for r in recs:
        out = router.route(r["text"])
        rows.append({"text": r["text"], "label": r.get("label"),
                     "source": r.get("source"), "session": r.get("session"),
                     "file": r.get("_file"), "sigil": r.get("sigil"),
                     "level_hint": r.get("level_hint"),
                     "pred": out["label"], "conf": out["confidence"],
                     "via": out["via"]})
    return rows


def metrics(rows):
    scored = [x for x in rows if x["label"] in ("command", "query")]
    n = len(scored)
    fp = sum(1 for x in scored if x["label"] == "command" and x["pred"] == "query")
    fn = sum(1 for x in scored if x["label"] == "query" and x["pred"] == "command")
    tot_cmd = sum(1 for x in scored if x["label"] == "command")
    tot_q = sum(1 for x in scored if x["label"] == "query")
    mixed = [x for x in rows if x["label"] == "mixed"]
    mixed_to_query = sum(1 for x in mixed if x["pred"] == "query")
    cal = []
    for lo, hi, name in BUCKETS:
        b = [x for x in scored if lo <= x["conf"] < hi]
        ok = sum(1 for x in b if x["pred"] == x["label"])
        cal.append({"bucket": name, "n": len(b),
                    "acc": round(ok / len(b), 4) if b else None})
    via = {}
    for x in rows:
        via.setdefault(x["via"], {"n": 0, "err": 0})
        via[x["via"]]["n"] += 1
        if x["label"] in ("command", "query") and x["pred"] != x["label"]:
            via[x["via"]]["err"] += 1
    by_source = {}
    for x in scored:
        s = str(x["source"])
        d = by_source.setdefault(s, {"n": 0, "fp": 0, "fn": 0})
        d["n"] += 1
        if x["label"] == "command" and x["pred"] == "query":
            d["fp"] += 1
        if x["label"] == "query" and x["pred"] == "command":
            d["fn"] += 1
    # Worst sessions: session-level error clusters (min 5 scored lines).
    by_sess = {}
    for x in scored:
        k = f"{x['source']}::{x['session']}"
        d = by_sess.setdefault(k, {"n": 0, "err": 0})
        d["n"] += 1
        if x["pred"] != x["label"]:
            d["err"] += 1
    worst = sorted(((k, v) for k, v in by_sess.items() if v["n"] >= 5),
                   key=lambda kv: kv[1]["err"] / kv[1]["n"], reverse=True)[:10]
    def dedup(rows):
        seen, out = set(), []
        for x in rows:
            if x["text"] not in seen:
                seen.add(x["text"])
                out.append(x)
        return out
    fps = dedup([x for x in scored
                 if x["label"] == "command" and x["pred"] == "query"])
    fps.sort(key=lambda x: -x["conf"])
    fns = dedup([x for x in scored
                 if x["label"] == "query" and x["pred"] == "command"])
    fns.sort(key=lambda x: -x["conf"])
    low = dedup(sorted(scored, key=lambda x: x["conf"]))[:20]
    adv_err = dedup([x for x in scored
                     if x["source"] == "adversarial" and x["pred"] != x["label"]])
    adv_err.sort(key=lambda x: -x["conf"])
    return {
        "n_scored": n, "n_mixed": len(mixed),
        "accuracy": round((n - fp - fn) / n, 4) if n else 0.0,
        "fp": fp, "fn": fn,
        "fp_rate": round(fp / tot_cmd, 4) if tot_cmd else 0.0,
        "fn_rate": round(fn / tot_q, 4) if tot_q else 0.0,
        "tot_command": tot_cmd, "tot_query": tot_q,
        "mixed_to_query": mixed_to_query,
        "calibration": cal, "via": via, "by_source": by_source,
        "worst_sessions": [{"session": k, **v} for k, v in worst],
        "top_fp": fps[:20], "top_fn": fns[:20], "lowest_conf": low,
        "adv_errors": adv_err,
    }


def render_md(rep, args):
    L = []
    L.append("# ash stress report (agent-driven campaign, local simulation)")
    L.append("")
    L.append(f"- Simulated: {args.hours}h x {args.rate}/h = "
             f"{args.hours * args.rate} lines (seed {args.seed}); "
             f"wall-clock {rep['wall_s']}s. Corpus cycles deterministically.")
    L.append(f"- Train: {', '.join(args.train)} ({rep['train_n']} lines, "
             f"command/query only). Eval = session/source-disjoint 20% holdout "
             f"({rep['eval_pool_n']} lines, {rep['eval_sessions']} sessions): no leakage.")
    L.append(f"- Eval files: {', '.join(args.eval)}")
    L.append(f"- Router: rules + Naive-Bayes ({', '.join(args.train)} vocab "
             f"{rep['vocab']}, model {rep['model_bytes']} bytes).")
    L.append("")
    L.append("## Headline (binary command/query lines)")
    L.append("")
    L.append(f"- n={rep['n_scored']} (+{rep['n_mixed']} mixed tracked separately)")
    L.append(f"- accuracy={rep['accuracy']} fp={rep['fp']} "
             f"(rate {rep['fp_rate']}) fn={rep['fn']} (rate {rep['fn_rate']})")
    L.append(f"- FP budget: <0.5% command->query. "
             f"{'PASS' if rep['fp_rate'] < 0.005 else 'MISS — see FP clusters below'}.")
    L.append(f"- mixed->query: {rep['mixed_to_query']}/{rep['n_mixed']} "
             f"(mixed should mostly stay shell at L1)")
    L.append("")
    L.append("## Calibration (confidence vs accuracy)")
    L.append("")
    for b in rep["calibration"]:
        L.append(f"- {b['bucket']}: n={b['n']} acc={b['acc']}")
    L.append("")
    L.append("## By source")
    L.append("")
    for s, d in sorted(rep["by_source"].items()):
        L.append(f"- {s}: n={d['n']} fp={d['fp']} fn={d['fn']}")
    L.append("")
    L.append("## By router path")
    L.append("")
    for v, d in sorted(rep["via"].items()):
        L.append(f"- {v}: n={d['n']} err={d['err']}")
    L.append("")
    L.append("## Worst sessions (>=5 lines)")
    L.append("")
    for w in rep["worst_sessions"][:10]:
        L.append(f"- {w['session']}: err={w['err']}/{w['n']}")
    L.append("")
    L.append("## Top false positives (command routed to agent — the expensive error)")
    L.append("")
    for x in rep["top_fp"]:
        L.append(f"- conf={x['conf']} via={x['via']} [{x['source']}] {x['text'][:120]}")
    if not rep["top_fp"]:
        L.append("- none")
    L.append("")
    L.append("## Top false negatives (query sent to shell)")
    L.append("")
    for x in rep["top_fn"]:
        L.append(f"- conf={x['conf']} via={x['via']} [{x['source']}] {x['text'][:120]}")
    if not rep["top_fn"]:
        L.append("- none")
    L.append("")
    L.append("## Adversarial hard-case errors (all, deduped)")
    L.append("")
    for x in rep["adv_errors"]:
        L.append(f"- true={x['label']} pred={x['pred']} conf={x['conf']} "
                 f"via={x['via']} hint={x.get('level_hint')} "
                 f"[{x.get('session')}] {x['text'][:120]}")
    if not rep["adv_errors"]:
        L.append("- none")
    L.append("")
    L.append("## Lowest-confidence lines (confirm-candidates)")
    L.append("")
    for x in rep["lowest_conf"][:20]:
        flag = "OK" if x["pred"] == x["label"] else "ERR"
        L.append(f"- conf={x['conf']} {flag} true={x['label']} "
                 f"pred={x['pred']} via={x['via']} {x['text'][:120]}")
    L.append("")
    return "\n".join(L) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--train", action="append",
                    default=["data/synthetic_seed.jsonl",
                             "data/hard_cases.jsonl",
                             "data/voice_queries.jsonl",
                             "data/agent_commands.jsonl",
                             "data/system_docs.jsonl",
                             "data/opencode_queries.jsonl",
                             "data/opencode_commands.jsonl",
                             "data/bus_queries.jsonl",
                             "data/bus_commands.jsonl",
                             "data/public_queries.jsonl",
                             "data/public_commands.jsonl"])
    ap.add_argument("--eval", action="append",
                    default=["data/agent_commands.jsonl",
                             "data/voice_queries.jsonl",
                             "data/hard_cases.jsonl"])
    ap.add_argument("--hours", type=float, default=24.0)
    ap.add_argument("--rate", type=float, default=5000.0)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--model-out", default="models/router-stress.json")
    ap.add_argument("--report", default="data/stress-report.md")
    ap.add_argument("--top-n", type=int, default=20)
    args = ap.parse_args()

    t0 = time.perf_counter()
    # Pool train+eval files, then session/source-disjoint split: the router
    # trains on whole sessions/sources and is scored on held-out ones.
    pool, seen_files = [], set()
    for p in (args.train or []) + (args.eval or []):
        if p in seen_files or not os.path.isfile(p):
            continue
        seen_files.add(p)
        pool += [r for r in read_jsonl(p) if r["label"] in ("command", "query")]
    tr_all, ev_all = split_disjoint(pool, eval_frac=0.2, seed=args.seed)
    # Ambiguous lines ride along for calibration only: same held-out
    # sessions, never trained on, never in headline metrics.
    ev_keys = {(r.get("source"), r.get("session")) for r in ev_all}
    amb = []
    for p in (args.train or []) + (args.eval or []):
        if not os.path.isfile(p):
            continue
        for r in read_jsonl(p):
            if r.get("label") in ("mixed", "out_of_scope", None) \
                    and (r.get("source"), r.get("session")) in ev_keys:
                amb.append(r)
    tr = tr_all
    router = train_router(tr)

    import json as _json
    model_blob = _json.dumps({"logprior": router.nb.logprior,
                              "loglik": router.nb.loglik,
                              "classes": list(router.nb.classes)})
    os.makedirs(os.path.dirname(args.model_out) or ".", exist_ok=True)
    with open(args.model_out, "w", encoding="utf-8") as f:
        f.write(model_blob)

    corpus = ev_all + amb
    total = int(args.hours * args.rate)
    rnd = random.Random(args.seed)
    idx = list(range(len(corpus)))
    rnd.shuffle(idx)
    # Deterministic cycling: reshuffle with seed+i each pass.
    stream, rnd2, k = [], random.Random(args.seed), 0
    while len(stream) < total:
        order = idx if k == 0 else None
        if order is None:
            order = list(range(len(corpus)))
            r = random.Random(args.seed + k)
            r.shuffle(order)
        need = total - len(stream)
        stream.extend(corpus[i] for i in order[:need])
        k += 1

    rows = score(router, stream)
    rep = metrics(rows)
    rep.update({"sim_lines": total, "sim_hours": args.hours, "rate": args.rate,
                "seed": args.seed, "train_n": len(tr),
                "eval_pool_n": len(ev_all),
                "eval_sessions": len({(r.get("source"), r.get("session"))
                                      for r in ev_all}),
                "vocab": len(router.nb.vocab),
                "model_bytes": os.path.getsize(args.model_out),
                "wall_s": round(time.perf_counter() - t0, 1),
                "eval_files": args.eval, "train_files": args.train})
    print(json.dumps({k: v for k, v in rep.items()
                      if k not in ("top_fp", "top_fn", "lowest_conf",
                                   "adv_errors")}, indent=2))
    md = render_md(rep, args)
    os.makedirs(os.path.dirname(args.report) or ".", exist_ok=True)
    with open(args.report, "w", encoding="utf-8") as f:
        f.write(md)
    print(f"report -> {args.report} ({len(md)} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())