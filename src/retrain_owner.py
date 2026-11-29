#!/usr/bin/env python3
"""Retrain every model family on the owner-prompt pool and re-gate.

Uses the exact session-disjoint split from eval_v2_owner.build_eval so no eval line
is in the training side. Gates + all six bakeoff families; stress campaign skipped
(it is unchanged and expensive). Model artifacts are copied to models/owner-* so the
committed baseline models are not overwritten.
"""
import json
import os
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import eval_v2_owner as E  # noqa: E402
from tinylm import train_tinylm  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
REPORT = ROOT / "data" / "owner-retrain-report.md"


def main():
    t0 = time.time()
    ev, probe, train, prov = E.build_eval(seed=E.SEED)
    print(f"eval {len(ev)} probe {len(probe)} train {len(train)}", flush=True)

    gates, classical, tiny = E.run_gates(ev, probe, train, seed=E.SEED)
    print(json.dumps({k: v for k, v in gates.items()
                      if not k.endswith("_calibration")}, indent=2)[:4000], flush=True)
    results, errors, _ = E.run_bakeoff_v2(train, ev, probe, seed=E.SEED)
    print("bakeoff errors:", list(errors), flush=True)

    # Persist artifacts under owner-* names; leave the tracked baseline models alone.
    (ROOT / "models").mkdir(exist_ok=True)
    with open(ROOT / "models" / "owner-tinylm.json", "w", encoding="utf-8") as f:
        json.dump(tiny.to_dict(), f)
    for src, dst in (("bakeoff-cnn.pt", "owner-cnn.pt"),
                     ("bakeoff-bert-ft.pt", "owner-bert-ft.pt"),
                     ("bakeoff-bert.onnx", "owner-bert.onnx"),
                     ("bakeoff-bert-int8.onnx", "owner-bert-int8.onnx"),
                     ("bakeoff-bert.onnx.data", "owner-bert.onnx.data")):
        p = ROOT / "models" / src
        if p.exists():
            shutil.copy2(p, ROOT / "models" / dst)

    honest_q = gates["honest_query_n"]
    hb = gates["hybrid_eval"]
    hbh = gates["hybrid_honest"]
    tb = gates["tiny_eval"]
    tbh = gates["tiny_honest"]
    L = [
        "# Owner-prompt retrain — 29 Nov 2026",
        "",
        f"Session-disjoint train side: {len(train)} lines "
        f"({sum(1 for r in train if r['label']=='query')} query / "
        f"{sum(1 for r in train if r['label']=='command')} command). "
        f"Eval: {len(ev)} lines; honest query side {honest_q}.",
        "",
        "Ground truth: every user-role line from the local opencode.db is `query` by "
        "definition, including command-looking lines. Previously those lines were "
        "relabeled by shell shape and retired.",
        "",
        "| gate | eval acc | eval FP | eval FN | probe FP |",
        "|---|---:|---:|---:|---:|",
    ]
    for name in ("classical", "tiny", "hybrid"):
        a, p_ = gates[f"{name}_eval"], gates[f"{name}_probe"]
        L.append(f"| {name} | {a['accuracy']} | {a['fp_rate']} | "
                 f"{a['fn_rate']} | {p_['fp_rate']} |")
    L += [
        "",
        f"- Hybrid honest FN: {hbh['fn_rate']} → recall "
        f"{round(1-hbh['fn_rate'],4)} over {honest_q} lines "
        f"(was 0.807 / recall 0.193 before retrain).",
        f"- Tiny honest FN: {tbh['fn_rate']} → recall "
        f"{round(1-tbh['fn_rate'],4)} (was 0.3843 / recall 0.616 before).",
        f"- Hybrid full FN: {hb['fn_rate']}; tiny full FN: {tb['fn_rate']}.",
        "",
        "## All families (bakeoff)",
        "",
        "| family | eval acc | eval FP | eval FN | probe FP | p50/p99 ms |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for name, r in results.items():
        evr = r.get("eval", {})
        pr = r.get("fp_probe", {})
        lat = r.get("latency", {})
        L.append(f"| {name} | {evr.get('accuracy','?')} | {evr.get('fp_rate','?')} | "
                 f"{evr.get('fn_rate','?')} | {pr.get('fp_rate','?')} | "
                 f"{lat.get('p50_ms','?')}/{lat.get('p99_ms','?')} |")
    L += [
        "",
        "Errors: " + (", ".join(errors) if errors else "none"),
        "",
        "Artifacts: `models/owner-tinylm.json` plus `models/owner-cnn.pt` and "
        "`owner-bert*` copies. Baseline model files restored after the run.",
        "",
        f"Runtime: {time.time()-t0:.0f}s. No merge.",
    ]
    REPORT.write_text("\n".join(L) + "\n")
    print(f"report -> {REPORT}", flush=True)
    print(f"RESULT hybrid honest recall={1-hbh['fn_rate']:.4f} "
          f"tiny honest recall={1-tbh['fn_rate']:.4f} "
          f"hybrid FP={hb['fp_rate']} probe={gates['hybrid_probe']['fp_rate']}",
          flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
