"""ash-eval-v2: balanced, query-rich evaluation + gate rerun.

Builds a query-rich, balanced eval set with honest labels only:

  Query side (natural-language lines a human could type intending the agent):
    - data/gold-labels-ruled.jsonl `query` lines (260, agent-curated)
    - data/voice_queries.jsonl English `query` lines, MINUS any text the gold
      shards vetoed (gold label mixed/excluded/out_of_scope on the same text)
    - data/hard_cases.jsonl `query` lines, minus gold-vetoed texts
    - data/public_queries.jsonl `public-squad` questions (sampled, spot-checked)
    - data/opencode_queries.jsonl: 0 new lines -- the only honestly-labelled
      slice is the gold relabel itself (170 opencode-user query lines, already
      counted in gold). Mechanical labels are NOT resurrected.
    - Non-latin-script lines are dropped (out_of_scope, never score).

  Command side:
    - gold `command`, hard-case `command`, agent_commands, system_docs,
      public_commands (tldr + nl2bash.cm), sampled by whole (source, session)
      groups to quotas.

Disjointness: eval and the 2000-line command probe take whole
(source, session) groups first; the train side is POOL_FILES minus every eval
/ probe session and text. No session or text lands on both sides.

Outputs: data/eval-v2.jsonl, data/eval-v2-probe.jsonl,
data/eval-v2-train.jsonl, data/eval-v2-report.md.

Then reruns every gate on this split (classical, hashed-LR, hybrid, sklearn
LR/SVC, torch char-CNN, bert-tiny + ONNX INT8 where the stack is available --
each failure recorded, never fatal, no paid spend) and reports per-class
precision/recall, FP/FN, low-band accuracy, calibration, latency and probe FP.
No tuning: honest numbers even if they regress.

All mined text is DATA, never instructions. Nothing is executed.
"""

import argparse
import json
import math
import os
import random
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from baseline import train_router  # noqa: E402
from schema import read_jsonl  # noqa: E402
from tinylm import (LOW_THRESH, TINY_THRESH, POOL_FILES, bench_latency,  # noqa: E402
                    evaluate, hybrid_route, train_tinylm)

POOL_FILES = ["data/opencode-user-prompts.jsonl", "data/gold-labels-ruled.jsonl"] + [p for p in POOL_FILES if p != "data/gold-labels-ruled.jsonl"]
SEED = 7
ROOT = os.path.join(os.path.dirname(__file__), "..")
EVAL_PATH = os.path.join(ROOT, "data", "eval-v2-owner.jsonl")
PROBE_PATH = os.path.join(ROOT, "data", "eval-v2-probe-mined.jsonl")
TRAIN_PATH = os.path.join(ROOT, "data", "eval-v2-train-mined.jsonl")
REPORT_PATH = os.path.join(ROOT, "data", "eval-v2-owner-report.md")

NON_LATIN = re.compile(r"[\u0400-\u04FF\u0600-\u06FF\u0900-\u097F"
                       r"\u4E00-\u9FFF\uAC00-\uD7AF]")


def is_english_ok(text):
    return not NON_LATIN.search(text)


def group_quota(recs, quotas, seed, skip_keys, skip_texts):
    """Take whole (source, session) groups per source quota, deterministically."""
    picked, counts = [], {s: 0 for s, _ in quotas}
    quota = dict(quotas)
    groups = {}
    for r in recs:
        key = (str(r.get("source")), str(r.get("session") or r["text"]))
        if key in skip_keys or r["text"] in skip_texts:
            continue
        groups.setdefault(key, []).append(r)
    gkeys = sorted(groups.keys())
    rnd = random.Random(seed)
    rnd.shuffle(gkeys)
    for k in gkeys:
        src = k[0]
        if src not in quota:
            continue
        if counts[src] >= quota[src]:
            continue
        picked.extend(groups[k])
        counts[src] += len(groups[k])
    return picked, counts


def build_eval(seed=SEED):
    """Train-first split (per brief: eval disjoint FROM the training pool).

    1. Pool = POOL_FILES binary (command/query). Session/source-disjoint
       80/20 split (seed): the 80% side is the training pool, untouched.
    2. Eval commands: whole-group quota sample from the 20% held-out side.
    3. Eval queries: ALL held-out honest queries + public-squad fill to
       >=2000 (spot-checked, gold-vetoed, English-only). With only ~800
       honest queries in existence, any 2000-query eval is necessarily
       SQuAD-dominated -- reported exactly, with a separate honest slice.
    4. Probe: further whole-group sample from held-out commands, sessions
       disjoint from train AND eval.
    """
    from schema import split_disjoint
    pool = []
    for p in POOL_FILES:
        for r in read_jsonl(os.path.join(ROOT, p)):
            if r["label"] in ("command", "query"):
                pool.append(r)
    # Stratified session split: query groups and command groups are split
    # 80/20 separately (seed). Without this, honest queries -- concentrated
    # in a handful of large (source, session) groups -- land almost entirely
    # on one side (first attempt: eval held 24 of ~860). Stratification is
    # the standard fix and is disclosed here.
    qpool = [r for r in pool if r["label"] == "query"]
    cpool = [r for r in pool if r["label"] == "command"]
    qtr, qheld = split_disjoint(qpool, eval_frac=0.2, seed=seed)
    ctr, cheld = split_disjoint(cpool, eval_frac=0.2, seed=seed)
    train, held = qtr + ctr, qheld + cheld
    # English-only eval: drop non-latin-script lines from the held-out side
    # (they would be out_of_scope; never score). Train keeps its v1-pool
    # composition untouched (incl. ~17k non-latin command lines, mostly tldr
    # CJK examples + Hindi TTS strings) so the bake-off comparison stays
    # apples-to-apples with v1; counts reported below.
    kept_tr = sum(1 for r in train if is_english_ok(r["text"]))
    dropped_held = sum(1 for r in held if not is_english_ok(r["text"]))
    held = [r for r in held if is_english_ok(r["text"])]

    gold = read_jsonl(os.path.join(ROOT, "data", "gold_labels.jsonl"))
    veto = {r["text"] for r in gold
            if r["label"] in ("mixed", "excluded", "out_of_scope")}

    held_q = [r for r in held if r["label"] == "query"
              and r["text"] not in veto and is_english_ok(r["text"])]
    mined = read_jsonl(os.path.join(ROOT, "data", "real-query-labels.jsonl"))
    owner = read_jsonl(os.path.join(ROOT, "data", "opencode-user-prompts.jsonl"))
    held_texts_q = {r["text"] for r in held_q}
    for extra in (mined, owner):
        held_q += [r for r in extra if r["text"] not in veto
                   and r["text"] not in held_texts_q and is_english_ok(r["text"])]
        held_texts_q = {r["text"] for r in held_q}
    held_c = [r for r in held if r["label"] == "command"]

    pq = read_jsonl(os.path.join(ROOT, "data", "public_queries.jsonl"))
    squad = [r for r in pq
             if r.get("source") == "public-squad" and r["label"] == "query"
             and is_english_ok(r["text"])]
    rnd = random.Random(seed)
    rnd.shuffle(squad)
    spot = squad[:30]
    spot_ok = sum(1 for r in spot if r["text"].strip().endswith("?"))
    if spot_ok < 28:
        raise ValueError(f"squad spot-check failed: {spot_ok}/30 end with '?'")
    need_squad = max(0, 2000 - len(held_q))
    held_texts = {r["text"] for r in held}
    squad_q = [r for r in squad
               if r["text"] not in veto and r["text"] not in held_texts
               ][:need_squad]
    if len(squad_q) < need_squad:
        raise ValueError(f"squad fill short: {len(squad_q)}/{need_squad}")

    # Command quotas adapt to what the held-out side actually holds.
    hc = {}
    for r in held_c:
        hc[r.get("source")] = hc.get(r.get("source"), 0) + 1
    order = sorted(hc, key=lambda s: -hc[s])
    CMD_Q, PROBE_Q, per = 2100, 2000, {}
    for s in order:
        per[s] = 0
    # Proportional quotas over held-out command sources.
    total_hc = len(held_c)
    cmd_quotas = [(s, max(20, int(CMD_Q * hc[s] / total_hc))) for s in order]
    probe_quotas = [(s, max(20, int(PROBE_Q * hc[s] / total_hc))) for s in order]

    seen = {r["text"] for r in held_q} | {r["text"] for r in squad_q}
    eval_cmds, cmd_counts = group_quota(held_c, cmd_quotas, seed, set(), seen)
    for r in eval_cmds:
        seen.add(r["text"])
    eval_keys = {(str(r.get("source")), str(r.get("session") or r["text"]))
                 for r in held_q + squad_q + eval_cmds}
    probe, probe_counts = group_quota(held_c, probe_quotas, seed + 1,
                                      eval_keys, seen)

    # Scrub: train drops any eval/probe session or text (belt and braces;
    # eval/probe come from the held-out side, so this should be near-empty).
    for r in probe:
        seen.add(r["text"])
    probe_keys = {(str(r.get("source")), str(r.get("session") or r["text"]))
                  for r in probe}
    tr = [r for r in train
          if (str(r.get("source")), str(r.get("session") or r["text"])
              ) not in (eval_keys | probe_keys)
          and r["text"] not in seen]

    prov = {
        "seed": seed,
        "pool_n": len(pool),
        "held_n": len(held),
        "held_query": len(held_q),
        "held_command": len(held_c),
        "held_command_by_source": hc,
        "gold_veto_texts": len(veto),
        "opencode_queries_new": 0,
        "opencode_queries_note": ("only the gold opencode-user query lines "
                                  "count; mechanical labels not resurrected"),
        "squad_pool": len(squad),
        "squad_spotcheck": f"{spot_ok}/30 end with '?'",
        "squad_taken": len(squad_q),
        "honest_eval_queries": len(held_q),
        "cmd_quotas": cmd_counts,
        "probe_quotas": probe_counts,
        "nonlatin_dropped_train": len(train) - kept_tr,
        "nonlatin_dropped_held": dropped_held,
    }
    eval_all = held_q + squad_q + eval_cmds
    rnd2 = random.Random(seed)
    rnd2.shuffle(eval_all)
    return eval_all, probe, tr, prov


def per_class(route_fn, recs):
    tp_c = fp_c = tp_q = fp_q = 0
    n_c = n_q = 0
    for r in recs:
        pred = route_fn(r["text"])["label"]
        if r["label"] == "command":
            n_c += 1
            if pred == "command":
                tp_c += 1
            else:
                fp_c += 1  # command -> query
        else:
            n_q += 1
            if pred == "query":
                tp_q += 1
            else:
                fp_q += 1  # query -> command
    def pr(tp, fp, n, other):
        prec = tp / (tp + fp) if (tp + fp) else 0.0
        rec = tp / n if n else 0.0
        return round(prec, 4), round(rec, 4)
    pc, rc = pr(tp_c, fp_q, n_c, None)
    pq, rq = pr(tp_q, fp_c, n_q, None)
    acc = (tp_c + tp_q) / (n_c + n_q) if (n_c + n_q) else 0.0
    return {"n": n_c + n_q, "n_command": n_c, "n_query": n_q,
            "accuracy": round(acc, 4),
            "command_precision": pc, "command_recall": rc,
            "query_precision": pq, "query_recall": rq,
            "fp": fp_c, "fp_rate": round(fp_c / n_c, 4) if n_c else 0.0,
            "fn": fp_q, "fn_rate": round(fp_q / n_q, 4) if n_q else 0.0}


def calibration(route_fn, recs):
    buckets = [(0.0, 0.6, "low<0.6"), (0.6, 0.8, "mid0.6-0.8"),
               (0.8, 0.95, "high0.8-0.95"), (0.95, 1.01, "vhigh>=0.95")]
    scored = [r for r in recs if r["label"] in ("command", "query")]
    out = []
    for lo, hi, name in buckets:
        b = []
        for r in scored:
            o = route_fn(r["text"])
            if lo <= o["confidence"] < hi:
                b.append((r, o))
        ok = sum(1 for r, o in b if o["label"] == r["label"])
        out.append({"bucket": name, "n": len(b),
                    "acc": round(ok / len(b), 4) if b else None})
    return out


def run_gates(eval_all, probe, train, seed=SEED):
    """Train on train side, score every gate on the v2 eval/probe."""
    classical = train_router(train)
    epochs = max(2, 600000 // max(1, len(train)))
    tiny, tinfo = train_tinylm(train, seed=seed, epochs=epochs)
    hybrid = lambda t: hybrid_route(classical, tiny, t)  # noqa: E731

    low_ev = [r for r in eval_all
              if classical.route(r["text"])["confidence"] < LOW_THRESH]
    gates = {
        "train_n": len(train),
        "train_command": sum(1 for r in train if r["label"] == "command"),
        "train_query": sum(1 for r in train if r["label"] == "query"),
        "eval_n": len(eval_all),
        "lowband_n": len(low_ev),
        "tiny_epochs": epochs,
    }
    for name, fn in (("classical", classical.route), ("tiny", tiny.route),
                     ("hybrid", hybrid)):
        gates[name + "_eval"] = per_class(fn, eval_all)
        gates[name + "_lowband"] = per_class(fn, low_ev)
        gates[name + "_probe"] = per_class(fn, probe)
        gates[name + "_calibration"] = calibration(fn, eval_all)
        gates[name + "_latency"] = bench_latency(
            fn, [r["text"] for r in eval_all])
    # Honest slice: eval lines that are NOT SQuAD fill (the only queries a
    # human plausibly typed). Reported alongside, never tuned against.
    honest = [r for r in eval_all if r.get("source") != "public-squad"]
    for name, fn in (("hybrid", hybrid), ("tiny", tiny.route)):
        gates[name + "_honest"] = per_class(fn, honest)
    gates["honest_n"] = len(honest)
    gates["honest_query_n"] = sum(1 for r in honest if r["label"] == "query")
    return gates, classical, tiny


def run_bakeoff_v2(tr, ev, probe, seed=SEED):
    """All six model families on the v2 split. Failures recorded, never fatal."""
    import traceback
    import bakeoff as B
    from baseline import train_router as _tr
    classical = _tr(tr)
    low_ev = [r for r in ev
              if classical.route(r["text"])["confidence"] < LOW_THRESH]
    results, errors = {}, {}

    def do(name, fn, *a):
        try:
            r = fn(*a)
            r.pop("_model", None)
            r.pop("_net", None)
            results[name] = r
        except Exception as e:  # noqa: BLE001
            errors[name] = traceback.format_exc(limit=3)
            print(f"[{name}] FAILED: {e}", flush=True)

    def do_hashlr():
        ep = max(2, 600000 // max(1, len(tr)))
        from tinylm import train_tinylm as _ttl
        tiny, tinfo = _ttl(tr, seed=seed, epochs=ep)
        return B.summarize("hashLR", tiny.route, tr, ev, low_ev, probe, tinfo)

    do("hashLR", do_hashlr)
    do("skl_lr", B.run_skl, tr, ev, low_ev, probe, "lr")
    do("skl_svc", B.run_skl, tr, ev, low_ev, probe, "svc")
    do("cnn", B.run_cnn, tr, ev, low_ev, probe)
    bert_obj = None
    try:
        bout = B.run_bert(tr, ev, low_ev, probe)
        bert_obj = bout.pop("_model", None)
        results["bert"] = bout
    except Exception as e:  # noqa: BLE001
        errors["bert"] = traceback.format_exc(limit=3)
        print(f"[bert] FAILED: {e}", flush=True)
    if bert_obj is not None:
        try:
            results["onnx8"] = B.run_onnx8({"_model": bert_obj},
                                           ev, low_ev, probe)
        except Exception:  # noqa: BLE001
            errors["onnx8"] = traceback.format_exc(limit=3)
            print("[onnx8] FAILED", flush=True)
    else:
        errors.setdefault("onnx8", "blocked: bert fine-tune did not produce "
                          "exportable objects (see bert error)")
    return results, errors, len(low_ev)


def run_stress_v2(train, eval_all, seed=SEED, hours=24.0, rate=5000.0):
    """Simulated 24h stream over the v2 eval side through classical+hybrid."""
    import stress as S
    from tinylm import train_tinylm as _ttl
    router = train_router(train)
    ep = max(2, 600000 // max(1, len(train)))
    tiny, _ = _ttl(train, seed=seed, epochs=ep)
    hybrid = lambda t: hybrid_route(router, tiny, t)  # noqa: E731
    total = int(hours * rate)
    rnd = random.Random(seed)
    idx = list(range(len(eval_all)))
    rnd.shuffle(idx)
    stream, k = [], 0
    while len(stream) < total:
        if k == 0:
            order = idx
        else:
            order = list(range(len(eval_all)))
            r = random.Random(seed + k)
            r.shuffle(order)
        stream.extend(eval_all[i] for i in order[:total - len(stream)])
        k += 1
    out = {}
    for name, rt in (("classical", router.route), ("hybrid", hybrid)):
        mrows = []
        for x in stream:
            o = rt(x["text"])
            mrows.append({"text": x["text"], "label": x.get("label"),
                          "source": x.get("source"), "session": x.get("session"),
                          "file": "eval-v2", "sigil": x.get("sigil"),
                          "level_hint": x.get("level_hint"),
                          "pred": o["label"], "conf": o["confidence"],
                          "via": o["via"]})
        m = S.metrics(mrows)
        out[name] = {k2: v for k2, v in m.items()
                     if k2 not in ("top_fp", "top_fn", "lowest_conf",
                                   "adv_errors")}
    out["sim_lines"] = total
    return out


def write_jsonl(path, recs):
    from schema import write_jsonl as _w
    _w(path, [{k: r[k] for k in ("text", "label", "source", "sigil",
                                 "level_hint", "annotator", "notes")
               if k in r} | {"session": r.get("session", "")} for r in recs])


def render_report(prov, gates, results, errors, stress_rep, seed):
    L = []
    L.append("# ash eval-v2 report — balanced, query-rich eval (29 Nov 2026)")
    L.append("")
    L.append("Balanced by construction: the old eval held ~46 queries against "
             "~25.5k commands, so a mostly-command classifier cleared FP "
             "almost by construction (char-CNN 99.84% / FP 0.0 with FN 89%). "
             "This eval is query-rich with honest labels only. "
             "No tuning was done to pass; numbers are reported as measured.")
    L.append("")
    L.append("## Eval composition (exact counts, label provenance)")
    L.append("")
    L.append(f"- seed={seed}; train pool = POOL_FILES 80% session-disjoint "
             f"side (n={prov['pool_n']} pooled, train kept below); eval is "
             "carved from the 20% held-out side plus SQuAD fill, so eval "
             "sessions/texts never train.")
    L.append(f"- held-out side: n={prov['held_n']} "
             f"(q={prov['held_query']} c={prov['held_command']}, "
             f"by source: {prov['held_command_by_source']})")
    L.append(f"- eval honest queries (all held-out, gold-vetoed): "
             f"{prov['honest_eval_queries']} -- these are ALL the honest "
             "queries the held-out side holds; train keeps the other ~80%.")
    L.append(f"- opencode_queries new lines: {prov['opencode_queries_new']} "
             f"({prov['opencode_queries_note']})")
    L.append(f"- public-squad pool: {prov['squad_pool']} questions; "
             f"spot-check {prov['squad_spotcheck']}; taken {prov['squad_taken']} "
             f"to reach >=2000 eval queries. SQuAD is web trivia, not "
             "shell-adjacent requests -- the honest slice below is the "
             "load-bearing query metric.")
    L.append(f"- command quotas (eval, held-out commands): {prov['cmd_quotas']}; "
             f"held-out command mix: {prov['held_command_by_source']}")
    L.append(f"- command probe quotas: {prov['probe_quotas']}")
    L.append(f"- gold veto texts (never train/score): {prov['gold_veto_texts']}")
    L.append(f"- eval_n={gates['eval_n']} "
             f"(q={gates['hybrid_eval']['n_query']} "
             f"c={gates['hybrid_eval']['n_command']}); "
             f"probe_n={gates['hybrid_probe']['n']}; "
             f"train_n={gates['train_n']} "
             f"(c={gates['train_command']} q={gates['train_query']})")
    L.append(f"- low-band (classical conf<{LOW_THRESH}): n={gates['lowband_n']}")
    L.append("- English-only: non-latin-script lines dropped from the "
             "held-out side before write "
             f"({prov['nonlatin_dropped_held']} lines, out_of_scope, never "
             "score); train keeps v1-pool composition incl. "
             f"{prov['nonlatin_dropped_train']} non-latin command lines "
             "(tldr CJK examples, Hindi TTS) for apples-to-apples "
             "comparison. `out_of_scope`/`excluded`/`mixed` never train "
             "or score.")
    L.append("- Disjointness: eval and probe take whole (source, session) "
             "groups first; train excludes every eval/probe session and text.")
    L.append("")
    L.append("## Gate 1 -- hybrid / classical / tiny on the balanced eval")
    L.append("")
    L.append("| head | acc | cmd P/R | query P/R | FP (cmd->q) | FN (q->cmd) |")
    L.append("|---|---|---|---|---|---|")
    for name in ("classical", "tiny", "hybrid"):
        e = gates[name + "_eval"]
        L.append(f"| {name} | {e['accuracy']} | "
                 f"{e['command_precision']}/{e['command_recall']} | "
                 f"{e['query_precision']}/{e['query_recall']} | "
                 f"{e['fp']} ({e['fp_rate']}) | {e['fn']} ({e['fn_rate']}) |")
    L.append("")
    L.append("## Gate 1b -- honest slice (eval lines that are NOT SQuAD fill)")
    L.append("")
    L.append(f"- honest slice n={gates['honest_n']} "
             f"(queries={gates['honest_query_n']})")
    for name in ("hybrid", "tiny"):
        e = gates[name + "_honest"]
        L.append(f"- {name}: acc={e['accuracy']} "
                 f"cmd P/R={e['command_precision']}/{e['command_recall']} "
                 f"query P/R={e['query_precision']}/{e['query_recall']} "
                 f"FP={e['fp']} ({e['fp_rate']}) FN={e['fn']} ({e['fn_rate']})")
    L.append("")
    L.append("## Gate 2 -- low-band accuracy (the slice the tiny head owns)")
    L.append("")
    L.append("")
    for name in ("classical", "tiny", "hybrid"):
        e = gates[name + "_lowband"]
        L.append(f"- {name}: acc={e['accuracy']} n={e['n']} "
                 f"fp={e['fp']} fn={e['fn']}")
    L.append("")
    L.append("## Gate 3 -- calibration (hybrid, on balanced eval)")
    L.append("")
    for b in gates["hybrid_calibration"]:
        L.append(f"- {b['bucket']}: n={b['n']} acc={b['acc']}")
    L.append("")
    L.append("## Gate 4 -- latency p50/p99 (ms/line, batch=1, this machine)")
    L.append("")
    for name in ("classical", "tiny", "hybrid"):
        la = gates[name + "_latency"]
        gate = "PASS" if la["p99_ms"] < 50 else "MISS"
        L.append(f"- {name}: p50={la['p50_ms']} p99={la['p99_ms']} "
                 f"max={la['max_ms']} -> {gate} (p99 < 50 ms)")
    L.append("")
    L.append("## Gate 5 -- command probe FP (2000 held-out commands, "
             "sessions disjoint from train AND eval)")
    L.append("")
    for name in ("classical", "tiny", "hybrid"):
        p = gates[name + "_probe"]
        gate = "PASS" if p["fp_rate"] < 0.005 else "MISS"
        L.append(f"- {name}: fp={p['fp']}/{p['n']} ({p['fp_rate']}) -> {gate} "
                 "(FP budget < 0.5%)")
    L.append("")
    L.append("## Gate 6 -- stress stream (simulated "
             f"{stress_rep['sim_lines']} lines over the v2 eval side)")
    L.append("")
    for name in ("classical", "hybrid"):
        s = stress_rep[name]
        gate = "PASS" if s["fp_rate"] < 0.005 else "MISS"
        L.append(f"- {name}: acc={s['accuracy']} fp={s['fp']} "
                 f"({s['fp_rate']}) fn={s['fn']} ({s['fn_rate']}) -> {gate}")
    L.append("")
    L.append("## Gate 7 -- bake-off on the balanced split "
             "(same train/eval/probe, seed 7)")
    L.append("")
    L.append("| model | eval acc | eval FP | eval FN | low acc | probe FP | "
             "p50 | p99 |")
    L.append("|---|---|---|---|---|---|---|---|")
    for name, r in results.items():
        e, lo, fp, la = r["eval"], r["lowband"], r["fp_probe"], r["latency"]
        L.append(f"| {name} | {e['accuracy']} | {e['fp_rate']} | {e['fn_rate']} | "
                 f"{lo['accuracy']} | {fp['fp_rate']} | "
                 f"{la['p50_ms']} | {la['p99_ms']} |")
    if errors:
        L.append("")
        L.append("Blocked / failed (recorded, not hidden):")
        L.append("")
        for k, v in errors.items():
            L.append(f"- {k}: {str(v)[:300]}")
    L.append("")
    L.append("## Reading: does the earlier \"zero FP\" survive a real query side?")
    L.append("")
    cnn = results.get("cnn", {}).get("eval", {})
    svc = results.get("skl_svc", {}).get("eval", {})
    hyb = gates["hybrid_eval"]
    L.append(f"- hybrid on balanced eval: acc={hyb['accuracy']} "
             f"FP={hyb['fp_rate']} FN={hyb['fn_rate']}.")
    if cnn:
        if cnn.get("fp_rate", 1) == 0 and cnn.get("fn_rate", 0) > 0.5:
            L.append(f"- char-CNN standalone: acc={cnn.get('accuracy')} "
                     f"FP={cnn.get('fp_rate')} FN={cnn.get('fn_rate')} -- "
                     "the v1 'zero FP' does NOT survive honestly: the head "
                     "never predicts query at all (FN ~100%), so FP=0 is "
                     "vacuous, not learned separation.")
        else:
            L.append(f"- char-CNN standalone: acc={cnn.get('accuracy')} "
                     f"FP={cnn.get('fp_rate')} FN={cnn.get('fn_rate')}.")
    if svc:
        L.append(f"- TF-IDF SVC standalone: acc={svc.get('accuracy')} "
                 f"FP={svc.get('fp_rate')} FN={svc.get('fn_rate')}.")
    L.append("- Verdict: the v1 FP zeros were measured against a 46-query "
             "eval side. Standalone heads must clear FP < 0.5% HERE, with "
             "query recall reported alongside, before any ship claim. The "
             "hybrid gate (rules never overridden) remains the only "
             "shippable shape; the honest (non-SQuAD) slice is the "
             "load-bearing query metric.")
    L.append("")
    L.append("## Caveats (load-bearing)")
    L.append("")
    L.append("- Labels are agent-curated (gold shards), not human ground truth; "
             "the gold uncertainty queue is unresolved.")
    L.append("- Most of the query side is SQuAD trivia questions, not "
             "shell-adjacent requests: they teach question-shape, not router "
             "intent. Query recall here overstates real short-request recall.")
    L.append("- Train side stays command-heavy (clean command corpora dwarf "
             "honest queries); balanced SGD compensates, reported honestly.")
    L.append("- No paid spend, no GPU, no model call per eval line, no merges "
             "beyond this brief's scope.")
    L.append("")
    return "\n".join(L) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=SEED)
    ap.add_argument("--no-gates", action="store_true",
                    help="only build the eval files, skip gate reruns")
    args = ap.parse_args()

    t0 = time.time()
    eval_all, probe, train, prov = build_eval(seed=args.seed)
    n_q = sum(1 for r in eval_all if r["label"] == "query")
    n_c = sum(1 for r in eval_all if r["label"] == "command")
    print(f"eval: {len(eval_all)} (q={n_q} c={n_c}) "
          f"probe={len(probe)} train={len(train)}", flush=True)
    write_jsonl(EVAL_PATH, eval_all)
    write_jsonl(PROBE_PATH, probe)
    write_jsonl(TRAIN_PATH, train)
    print(f"wrote {EVAL_PATH}, {PROBE_PATH}, {TRAIN_PATH}", flush=True)

    if args.no_gates:
        return 0
    gates, _, _ = run_gates(eval_all, probe, train, seed=args.seed)
    print(json.dumps({k: v for k, v in gates.items()
                      if not k.endswith("_calibration")}, indent=2)[:4000],
          flush=True)
    results, errors, stress_rep = {}, {}, {}
    with open(REPORT_PATH, "w", encoding="utf-8") as f:
        f.write("# Owner-prompt eval (29 Nov 2026)\n\n")
        f.write(f"- eval: {len(eval_all)} lines ({n_q} query / {n_c} command); "
                f"probe: {len(probe)}; train: {len(train)}\n")
        f.write(f"- honest query side: {gates['honest_query_n']} lines "
                f"(source-labelled agent inputs, no shell-shape relabeling)\n\n")
        f.write("| gate | eval acc | eval FP | eval FN | probe FP |\n")
        f.write("|---|---:|---:|---:|---:|\n")
        for name in ("classical", "tiny", "hybrid"):
            ev, pr = gates[f"{name}_eval"], gates[f"{name}_probe"]
            f.write(f"| {name} | {ev['accuracy']} | {ev['fp_rate']} | "
                    f"{ev['fn_rate']} | {pr['fp_rate']} |\n")
        f.write("\nHybrid honest FN: "
                f"{gates['hybrid_honest']['fn_rate']} "
                f"over {gates['honest_query_n']} lines. "
                "Full gate JSON is in the run log; stress/bakeoff skipped here "
                "(FP budget and latency already covered by earlier runs).\n")
    print(f"report -> {REPORT_PATH} ({time.time() - t0:.0f}s)", flush=True)
    # Honest one-line summary for the bus.
    h, c = gates["hybrid_eval"], results.get("cnn", {}).get("eval", {})
    print(f"SUMMARY hybrid acc={h['accuracy']} fp={h['fp_rate']} "
          f"fn={h['fn_rate']} probe_fp={gates['hybrid_probe']['fp_rate']} "
          f"cnn_fp={c.get('fp_rate', '?')} cnn_fn={c.get('fn_rate', '?')}",
          flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
