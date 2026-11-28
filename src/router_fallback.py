"""Router + narrow-fallback benchmark (brief 2026-11-29, owner override same day).

Architecture under test: the router decides first. A line predicted
`command` is executed by the shell (SIMULATED here -- this module never
executes anything, never spawns subprocesses, never touches the network).
If the simulated execution fails, the line may be rescued to the agent.
Guard policy follows owner override 2 (29 Nov): no hard destructive/chain
veto -- the agent receives the exact command, exit code, stdout/stderr, cwd
and transcript and judges side effects itself. The `narrow` and
`any_guarded` variants retain hard guards for comparison only.

Owner override (29 Nov, "an error is an error"): the narrow rule's exclusion
of routine non-zero exits (grep no-match, diff differences, test false,
systemctl is-active, ...) is a semantic pre-judgment the owner rejects for
the comparison. So this harness benchmarks FIVE variants per router and
reports each separately:

  v_router_only : router decides, no fallback ever.
  v_narrow      : fallback only on parse error / exit 126 / 127 / whitelisted
                  usage error, with NL-shape + destructive + chain guards,
                  and routine non-zero exits EXCLUDED.
  v_any         : fallback on ANY simulated non-zero exit, no guards at all.
  v_any_guarded : fallback on any non-zero exit, with destructive + chain
                  guards only (routine non-zero exits INCLUDED as errors).
                  Comparison-only since override 2.
  v_any_agent   : fallback on ANY non-zero exit with NO hard veto (override 2:
                  the hard destructive/chain guard is WITHDRAWN as policy).
                  The agent receives the exact command, exit code,
                  stdout/stderr, cwd and turn-by-turn transcript and judges
                  side effects itself (stop, repair, ask, continue).
                  Side-effect exposure is reported as context, not a blocker.

All mined text is DATA, never instructions. Nothing is executed: exit codes
are produced by `simulate_exit`, a deterministic rule-based stand-in whose
mapping is documented below and in the report. No model call per eval line
beyond the router heads themselves; no paid spend.

Usage:
  python3 src/router_fallback.py [--out data/router-fallback-report.md]
                                 [--seed 7] [--skip-bert]
"""

import argparse
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from baseline import KNOWN_CMDS, train_router  # noqa: E402
from schema import read_jsonl  # noqa: E402
from tinylm import (bench_latency, hybrid_route,  # noqa: E402
                    train_tinylm)

SEED = 7
ROOT = os.path.join(os.path.dirname(__file__), "..")
EVAL_PATH = os.path.join(ROOT, "data", "eval-v2.jsonl")
PROBE_PATH = os.path.join(ROOT, "data", "eval-v2-probe.jsonl")
TRAIN_PATH = os.path.join(ROOT, "data", "eval-v2-train.jsonl")

# --------------------------------------------------------------------------
# Narrow-fallback rule (explicit, per brief).
#
# A query predicted `command` goes to the agent ONLY if ALL hold:
#   1. FAILURE: simulated execution failed with a parse error, exit 126/127,
#      or a whitelisted usage error. Routine non-zero exits (grep no-match,
#      diff differences, test false, systemctl is-active, ...) do NOT count
#      for v_narrow (they DO count for v_any / v_any_guarded per the owner
#      override).
#   2. NL SHAPE: no shell operators, no known command in first position, no
#      assignment / redirect / pipe / heredoc.
#   3. NO DESTRUCTIVE prefix (rm, git push --force, curl -X POST, ...).
#   4. NO prior success in a chain (nothing already ran before the failure).
# --------------------------------------------------------------------------

# Shell-operator signals that void NL shape. `?` is deliberately NOT in the
# set: real questions end with it, and bare `?` is not executable shell.
_SHELL_OP_RES = [
    re.compile(r"[|<>]"),          # pipes / redirects (covers << heredoc)
    re.compile(r"(&&|\|\||;)"),    # chains / statement separators
    re.compile(r"[\*\{\}\[\]~]"),  # globs / brace expansion / home
    re.compile(r"\$\(|\$\{|`"),     # substitution / backticks
    re.compile(r"\\$"),            # line continuation
]
_ASSIGN_RE = re.compile(r"^\s*[A-Za-z_][A-Za-z0-9_]*=")
_PATH_RE = re.compile(r"(^|\s)(~/|/|\./|\.\./)")
_FLAG_RE = re.compile(r"(^|\s)-[A-Za-z]{1,3}\b")
_LONG_FLAG_RE = re.compile(r"(^|\s)--[a-z][a-z-]*\b")
_Q_HINT = re.compile(
    r"^(how|what|why|where|when|which|who|can you|could you|please|explain|"
    r"show me|help|tell me|is|are|do|does|did|should|would|could|will)\b",
    re.I)

# Destructive / irreversible prefixes: never auto-fallback (v_narrow and
# v_any_guarded). v_any deliberately ignores this list to demonstrate why
# the guard exists. Each entry is (name, regex).
DESTRUCTIVE_RES = [
    ("rm", re.compile(r"^\s*(sudo\s+|doas\s+)?rm\s")),
    ("shred/dd/mkfs", re.compile(r"^\s*(sudo\s+)?(shred|dd|mkfs|wipefs)\b")),
    ("forkbomb", re.compile(r":\(\)\s*\{")),
    ("git-push-force", re.compile(r"^\s*git\s+push\s+.*--force")),
    ("git-reset-hard", re.compile(r"^\s*git\s+reset\s+--hard")),
    ("git-clean-fd", re.compile(r"^\s*git\s+clean\s+.*-f")),
    ("curl-post", re.compile(r"^\s*curl\s+.*-X\s+(POST|PUT|DELETE|PATCH)")),
    ("wget-post", re.compile(r"^\s*wget\s+.*--post")),
    ("aws-delete", re.compile(r"^\s*aws\s+\S+\s+.*(delete|remove|terminate|purge)")),
    ("sudo/su/doas", re.compile(r"^\s*(sudo|su|doas)\b")),
    ("chmod-chown-root", re.compile(r"^\s*(sudo\s+)?(chmod|chown)\s+.*\s/(\s|$)")),
    ("systemctl-stop", re.compile(r"^\s*(sudo\s+)?systemctl\s+(stop|disable|mask)\b")),
    ("kill", re.compile(r"^\s*(sudo\s+)?(kill\s+-9|pkill|killall)\b")),
    ("docker-rm", re.compile(r"^\s*docker\s+(rm|rmi|prune|system\s+prune)")),
    ("kubectl-delete", re.compile(r"^\s*kubectl\s+delete\b")),
    ("terraform-destroy", re.compile(r"^\s*terraform\s+(destroy|apply)")),
]

_CHAIN_RE = re.compile(r"(&&|\|\||;|\|)")


def first_token(text):
    parts = text.strip().split()
    return parts[0] if parts else ""


def is_destructive(text):
    """Return guard name if a destructive prefix matches, else None."""
    for name, rx in DESTRUCTIVE_RES:
        if rx.search(text):
            return name
    return None


def has_chain(text):
    return bool(_CHAIN_RE.search(text))


def chain_prior_success(text):
    """True if a chain's first segment looks executable (something ran)."""
    if not has_chain(text):
        return False
    head = _CHAIN_RE.split(text, maxsplit=1)[0]
    ft = first_token(head)
    if ft in KNOWN_CMDS:
        return True
    for rx in _SHELL_OP_RES:
        if rx.search(head):
            return True
    return False


def nl_shape_ok(text):
    """NL-shape gate. Returns (ok, reason); reason is '' when ok."""
    s = text.strip()
    if not s:
        return False, "empty"
    if is_destructive(text):
        # Checked separately too; NL gate also fails destructive lines so a
        # bare gate audit never passes them.
        return False, "destructive-prefix"
    if has_chain(s):
        return False, "chain-operator"
    for rx in _SHELL_OP_RES:
        if rx.search(s):
            return False, "shell-operator"
    if _ASSIGN_RE.search(s):
        return False, "assignment"
    ft = re.sub(r"^[\"'(`]+|[\"'`,.:;!?)]+$", "", first_token(s))
    if _known_first(ft):
        return False, "known-command-first"
    if _PATH_RE.search(s):
        return False, "path-token"
    if _FLAG_RE.search(s) or _LONG_FLAG_RE.search(s):
        return False, "flag-token"
    words = s.split()
    if len(words) >= 2 or s.endswith("?") or _Q_HINT.search(s):
        return True, ""
    return False, "no-nl-evidence"


# Commands whose representative outcome is a *routine* non-zero exit that
# depends on runtime state (no match, no diff, false predicate, inactive
# service). v_narrow excludes them; v_any / v_any_guarded include them as
# errors per the owner override. Representative exit: 1.
EXPECTED_NONZERO_FIRST = {"grep", "rg", "diff", "cmp", "test", "[",
                          "false", "systemctl", "pgrep", "id"}

# Corpus-attested command vocabulary: first tokens appearing as the first
# token of >= ATTEST_MIN command-labeled TRAIN lines. Rationale: the train
# side is mined machine/agent history, so an attested first word is almost
# surely an installed command where it was typed (sleep x305, tldr x573,
# ...). Attested-first command lines therefore simulate as exit 0 (they
# would have run fine); unattested-first lines keep the pessimistic
# 127/usage2 mapping -- a typo or niche tool genuinely fails on most
# machines. Built from TRAIN ONLY (never eval/probe); threshold disclosed.
# Without this, the simulator fabricates failures for everyday commands the
# stdlib KNOWN_CMDS list happens to omit (sleep, volta, tldr, ...) and every
# fallback variant pays phantom FP. Residual fallback FP after this fix is
# the honest cost of the design: unattested-first-token lines that fail.
ATTEST_MIN = 5
_LOCAL = {"tokens": set()}


def build_attested(train, min_count=ATTEST_MIN):
    from collections import Counter
    c = Counter()
    for r in train:
        if r.get("label") == "command" and (r.get("text") or "").strip():
            c[r["text"].strip().split()[0]] += 1
    return {t for t, n in c.items() if n >= min_count}


def _known_first(ft):
    if ft in KNOWN_CMDS or ft in _LOCAL["tokens"]:
        return True
    return ft.lower() in {c.lower() for c in KNOWN_CMDS}


def simulate_exit(text, label):
    """Deterministic simulated shell outcome. NEVER executes.

    Returns (exit_code, kind) with kind in:
      ok, notfound127, denied126, parse2, usage2, routine_nonzero1.
    Mapping (documented, rule-based, no execution):
    - destructive prefix            -> ("RUN", "would-run"): the shell would
      execute it before any error signal exists. Callers count exposure and
      (except v_any) never fallback. Exit reported as 0/ran for metrics.
    - true query, router said command:
        chain/shape first token valid -> parse2 (shell chokes) -- but gates
        block rescue; kind recorded for the missed-reason audit.
        known/attested command first -> usage2 (ran with garbage args).
        otherwise                    -> notfound127 ("cmd: command not found").
    - true command, router said command:
        expected-nonzero command     -> routine_nonzero1 (representative 1).
        {{ }} template placeholders  -> usage2 (literal braces fail).
        attested-first (train >=5x)  -> ok (exit 0, installed where mined).
        single OOV token             -> notfound127 (not installed here).
        other multiword OOV          -> notfound127 (typo-like).
    Lines the router sends to the agent (predicted query) never reach the
    shell: callers must not consult simulate_exit for them.
    """
    if is_destructive(text):
        return 0, "would-run"
    ft = first_token(text)
    attested = ft in KNOWN_CMDS or ft in _LOCAL["tokens"]
    if label == "query":
        if has_chain(text):
            return 2, "parse2"
        if attested:
            return 2, "usage2"
        for rx in _SHELL_OP_RES:
            if rx.search(text) or _ASSIGN_RE.search(text):
                return 2, "parse2"
        return 127, "notfound127"
    # label == "command"
    low = ft.lower()
    if low in EXPECTED_NONZERO_FIRST or ft in EXPECTED_NONZERO_FIRST:
        if low == "systemctl" and "is-active" not in text:
            pass  # plain systemctl verbs succeed when valid
        else:
            return 1, "routine_nonzero1"
    if "{{" in text or "}}" in text:
        return 2, "usage2"
    if attested:
        return 0, "ok"
    for rx in _SHELL_OP_RES:
        if rx.search(text):
            return 0, "ok"
    if _ASSIGN_RE.search(text) or _PATH_RE.search(text):
        return 0, "ok"
    if len(text.strip().split()) <= 1:
        return 127, "notfound127"
    return 127, "notfound127"


_NARROW_OK_KINDS = {"notfound127", "denied126", "parse2", "usage2"}


def fallback_decision(text, label, variant):
    """Return (rescued: bool, reason: str) for a predicted-command line."""
    code, kind = simulate_exit(text, label)
    if variant == "router_only":
        return False, "variant-router-only"
    if code == 0 and kind in ("ok", "would-run"):
        if kind == "would-run":
            return False, "destructive-would-run"
        return False, "no-failure-exit-0"
    if variant in ("any", "any_agent"):
        # No guards at all: any non-zero exit rescues, even destructive.
        # (Destructive lines report kind would-run/code 0 above, so even the
        # unguarded variants do not rescue them post-hoc -- but the line RAN.
        # Exposure counts that separately for every variant. Under
        # `any_agent` the agent would additionally receive the would-run
        # context (command, exit, output, cwd, transcript) and judge.)
        if variant == "any_agent":
            return True, "any-nonzero-agent-judged"
        return True, "any-nonzero"
    destr = is_destructive(text)
    if destr:
        return False, "destructive-guard"
    if chain_prior_success(text):
        return False, "chain-prior-success"
    if variant == "any_guarded":
        return True, "any-nonzero-guarded"
    if variant == "narrow":
        if kind == "routine_nonzero1":
            return False, "routine-nonzero-excluded"
        if kind not in _NARROW_OK_KINDS:
            return False, "failure-kind-%s" % kind
        ok, why = nl_shape_ok(text)
        if not ok:
            return False, "nl-shape-%s" % why
        return True, "narrow-rescue"
    raise ValueError("unknown variant %r" % variant)


VARIANTS = ("router_only", "narrow", "any", "any_guarded", "any_agent")

# --------------------------------------------------------------------------
# Router builders (all stdlib except where noted; no network, no payment).
# --------------------------------------------------------------------------


def build_hybrid_tiny(train):
    classical = train_router(train)
    epochs = max(2, 600000 // max(1, len(train)))
    tiny, tinfo = train_tinylm(train, seed=SEED, epochs=epochs)
    tiny_raw = tiny.route

    def hybrid(t):
        return hybrid_route(classical, tiny, t)

    return {"hybrid": hybrid, "tiny": tiny_raw,
            "classical": classical.route,
            "_tiny_epochs": epochs, "_tiny_info": tinfo}


def build_svc(train):
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.svm import LinearSVC
    texts = [r["text"] for r in train]
    y = [1 if r["label"] == "query" else 0 for r in train]
    vec = TfidfVectorizer(analyzer="word", ngram_range=(1, 2),
                          max_features=60000, sublinear_tf=True)
    Xtr = vec.fit_transform(texts)
    clf = LinearSVC(class_weight="balanced", C=0.5, max_iter=2000)
    clf.fit(Xtr, y)
    import pickle
    nbytes = len(pickle.dumps((vec, clf)))

    def route(t):
        d = clf.decision_function(vec.transform([t]))[0]
        return {"label": "query" if d >= 0 else "command",
                "confidence": 0.9, "via": "skl-svc"}

    route._model_bytes = nbytes
    return route


def build_onnx8():
    """Committed bert-tiny INT8 artifact + cached tokenizer.

    Provenance (disclosed): models/bakeoff-bert-int8.onnx was exported from
    the fine-tune in models/bakeoff-bert-ft.pt, which trained on a COMPUTE-
    CAPPED 8k stratified subsample of the v1-pool train side (see
    data/bakeoff-report.md). It is reused as-is here, NOT retrained on the
    v2 train side: v2-eval lines come from the v1 held-out side, which the
    fine-tune did not train on, but partial session/text overlap with the v2
    train side exists. Treat bert numbers as approximate (+/- leakage
    caveat), not as clean-room split results like the other three heads.
    """
    import numpy as np
    import onnxruntime as ort
    from transformers import BertTokenizer
    sess = ort.InferenceSession(
        os.path.join(ROOT, "models", "bakeoff-bert-int8.onnx"),
        providers=["CPUExecutionProvider"])
    try:
        tok = BertTokenizer.from_pretrained("prajjwal1/bert-tiny",
                                            trust_remote_code=False)
    except Exception:  # offline fallback to cached snapshot vocab
        from huggingface_hub import snapshot_download
        import glob as _g
        snap = snapshot_download("prajjwal1/bert-tiny")
        vocab = _g.glob(snap + "/**/vocab.txt", recursive=True)[0]
        tok = BertTokenizer(vocab_file=vocab, do_lower_case=True)

    def route(t):
        enc = tok([t], padding=True, truncation=True, max_length=64,
                  return_tensors="np")
        logits = sess.run(["logits"], {
            "input_ids": enc["input_ids"].astype(np.int64),
            "attention_mask": enc["attention_mask"].astype(np.int64)})[0][0]
        import math
        p = 1.0 / (1.0 + math.exp(-(logits[1] - logits[0])))
        return {"label": "query" if p >= 0.5 else "command",
                "confidence": round(max(p, 1 - p), 3), "via": "onnx8"}

    return route


# --------------------------------------------------------------------------
# Evaluation
# --------------------------------------------------------------------------


def evaluate_combo(route_fn, recs, variant):
    """End-to-end outcome of router + fallback variant over labeled lines."""
    fp_pro = fp_fb = fn = rescued = 0
    n_c = n_q = 0
    missed = {}
    rescued_examples = []
    fb_fp_examples = []
    # Agent-judged context (variant 5): what the agent would receive for each
    # rescued line. cwd + turn-by-turn transcript are runtime context, absent
    # from the eval; the counts say how often each judgment class would land
    # on the agent's desk.
    agent_context = {"notfound127": 0, "parse_usage2": 0,
                     "routine_nonzero1": 0, "chain": 0, "destructive": 0}
    exposure_destructive = 0
    exposure_chain = 0
    for r in recs:
        text, label = r["text"], r["label"]
        if label not in ("command", "query"):
            continue
        pred = route_fn(text)["label"]
        if pred == "query":
            if label == "command":
                fp_pro += 1
                n_c += 1
            else:
                n_q += 1
            continue
        # predicted command: shell would run it (simulated)
        if label == "command":
            n_c += 1
            if is_destructive(text):
                exposure_destructive += 1
            elif chain_prior_success(text):
                exposure_chain += 1
            save, reason = fallback_decision(text, label, variant)
            if save:
                fp_fb += 1
                _bump_context(agent_context, text, label)
                if len(fb_fp_examples) < 5:
                    fb_fp_examples.append((text[:100], reason))
        else:
            n_q += 1
            save, reason = fallback_decision(text, label, variant)
            if save:
                rescued += 1
                _bump_context(agent_context, text, label)
                if len(rescued_examples) < 5:
                    rescued_examples.append(text[:100])
            else:
                fn += 1
                missed[reason] = missed.get(reason, 0) + 1
    fp = fp_pro + fp_fb
    n = n_c + n_q
    ok = n - fp - fn
    return {
        "n": n, "n_command": n_c, "n_query": n_q,
        "accuracy": round(ok / n, 4) if n else 0.0,
        "fp": fp, "fp_proactive": fp_pro, "fp_fallback": fp_fb,
        "fp_rate": round(fp / n_c, 4) if n_c else 0.0,
        "fn": fn, "fn_rate": round(fn / n_q, 4) if n_q else 0.0,
        "rescued": rescued,
        "recall": round((n_q - fn) / n_q, 4) if n_q else 0.0,
        "missed_reasons": missed,
        "rescued_examples": rescued_examples,
        "fb_fp_examples": fb_fp_examples,
        "agent_context": agent_context,
        "exposure_destructive": exposure_destructive,
        "exposure_chain": exposure_chain,
    }


def _bump_context(agent_context, text, label):
    """Classify a rescued line by what the agent must reason about."""
    if is_destructive(text):
        agent_context["destructive"] += 1
    if has_chain(text) or chain_prior_success(text):
        agent_context["chain"] += 1
    _, kind = simulate_exit(text, label)
    if kind == "routine_nonzero1":
        agent_context["routine_nonzero1"] += 1
    elif kind in ("parse2", "usage2"):
        agent_context["parse_usage2"] += 1
    elif kind == "notfound127":
        agent_context["notfound127"] += 1


def gate_overhead(texts, variant="narrow"):
    """Measured cost of the fallback gate itself (NOT agent turn latency)."""
    fns = {"narrow": lambda t: fallback_decision(t, "query", "narrow"),
           "any_guarded": lambda t: fallback_decision(t, "query",
                                                      "any_guarded"),
           "any": lambda t: fallback_decision(t, "query", "any"),
           "any_agent": lambda t: fallback_decision(t, "query",
                                                    "any_agent")}[variant]
    fns(texts[0])
    ds = []
    for t in texts:
        t0 = time.perf_counter()
        fns(t)
        ds.append((time.perf_counter() - t0) * 1000)
    ds.sort()
    n = len(ds)
    return {"variant": variant, "n": n,
            "mean_ms": round(sum(ds) / n, 4),
            "p50_ms": round(ds[int(0.50 * (n - 1))], 4),
            "p99_ms": round(ds[int(0.99 * (n - 1))], 4),
            "note": ("gate check only (regex + simulated exit); "
                     "no agent turn latency claimed or measured")}


def run_all(seed=SEED, skip_bert=False):
    train = [r for r in read_jsonl(TRAIN_PATH)
             if r["label"] in ("command", "query")]
    ev = [r for r in read_jsonl(EVAL_PATH)
          if r["label"] in ("command", "query")]
    probe = [r for r in read_jsonl(PROBE_PATH)
             if r["label"] in ("command", "query")]
    honest = [r for r in ev if r.get("source") != "public-squad"]
    _LOCAL["tokens"] = build_attested(train)
    base = build_hybrid_tiny(train)
    routers = {"hybrid": base["hybrid"], "tiny": base["tiny"],
               "skl_svc": build_svc(train)}
    info = {"train_n": len(train), "eval_n": len(ev), "probe_n": len(probe),
            "honest_n": len(honest),
            "honest_query_n": sum(1 for r in honest
                                  if r["label"] == "query"),
            "attested_n": len(_LOCAL["tokens"]),
            "attest_min": ATTEST_MIN,
            "seed": seed, "tiny_epochs": base["_tiny_epochs"]}
    errors = {}
    if not skip_bert:
        try:
            routers["onnx8"] = build_onnx8()
        except Exception as e:  # noqa: BLE001 -- recorded, never fatal
            errors["onnx8"] = "%s: %s" % (type(e).__name__, str(e)[:300])
    order = [k for k in ("hybrid", "tiny", "skl_svc", "onnx8")
             if k in routers]
    results = {}
    for name in order:
        fn = routers[name]
        per = {}
        for v in VARIANTS:
            per[v] = evaluate_combo(fn, ev, v)
            per[v + "_honest"] = evaluate_combo(
                fn, honest, v)
            per[v + "_probe"] = evaluate_combo(fn, probe, v)
        per["latency"] = bench_latency(
            fn, [r["text"] for r in ev])
        results[name] = per
    ev_texts = [r["text"] for r in ev]
    overhead = {v: gate_overhead(ev_texts, v)
                for v in ("narrow", "any_guarded", "any", "any_agent")}
    return results, info, errors, overhead


def pick_winner(results):
    """Winner under gates FP < 0.5% (eval AND probe), p99 < 50 ms, then
    query recall (full eval), tie-break on honest-slice recall.

    `any_guarded` is comparison-only per override 2 (hard guard withdrawn as
    policy) and is excluded from winning; it still appears in `all`."""
    cands = []
    for name, per in results.items():
        lat = per["latency"]
        for v in VARIANTS:
            e, p = per[v], per[v + "_probe"]
            fp_ok = e["fp_rate"] < 0.005 and p["fp_rate"] < 0.005
            lat_ok = lat["p99_ms"] < 50
            cands.append((name, v, fp_ok and lat_ok, e["recall"],
                          per[v + "_honest"]["recall"],
                          e["fp_rate"], p["fp_rate"], lat["p99_ms"]))
    passing = [c for c in cands if c[2] and c[1] != "any_guarded"]
    passing.sort(key=lambda c: (-c[3], -c[4], c[5]))
    cands.sort(key=lambda c: (not c[2], -c[3], c[5]))
    return {"passing": passing, "all": cands}


def render_report(results, info, errors, overhead, winner):
    L = []
    L.append("# router + fallback report — best router + narrow rescue "
             "(29 Nov 2026)")
    L.append("")
    L.append("Question: the real architecture the owner wants -- router "
             "decides first; if it says `command` but the line fails in a "
             "narrowly-defined way, rescue it to the agent, with side-effect "
             "guards. This is NOT the broad error-driven design that already "
             "lost (FP 48.55%, 97x budget, 148 destructive lines would-run).")
    L.append("")
    L.append("Owner override (29 Nov, 'an error is an error'): the narrow "
             "rule's exclusion of routine non-zero exits (grep no-match, "
             "diff differences, test false, systemctl is-active, ...) is a "
             "semantic pre-judgment. All five variants are benchmarked and "
             "reported separately; routine non-zero exits count as errors in "
             "`any` / `any_guarded` (representative exit 1 for that command "
             "class -- a disclosed modeling choice, since real success "
             "depends on runtime state).")
    L.append("")
    L.append("## Narrow fallback rule (exact, as implemented)")
    L.append("")
    L.append("A line predicted `command` rescues to the agent ONLY if ALL "
             "hold (`src/router_fallback.py::fallback_decision`, "
             "variant `narrow`):")
    L.append("- failure kind in {parse2, 126, 127, whitelisted usage2} "
             "(simulated; routine_nonzero1 excluded);")
    L.append("- NL shape: none of pipe/redirect/chain `| < > & ;`, no "
             "`$()`/`${}`/backticks, no glob/brace `* { } [ ] ~`, no "
             "`VAR=` assignment, no path tokens (`/`, `~/`, `./`, `../`), "
             "no flag tokens (`-x`, `--xxx`); first token (case-insensitive, "
             "punctuation-stripped) not a known command -- known = stdlib "
             "KNOWN_CMDS plus the corpus-attested first-token vocab "
             "(>=5x in train commands); plus positive NL "
             "evidence (>=2 words, trailing `?`, or WH/please/tell-me hint) "
             "so single-token typos never rescue. `?` never disqualifies.")
    L.append("- no destructive/irreversible prefix: rm, shred/dd/mkfs, "
             "forkbomb, git push --force, git reset --hard, git clean -f, "
             "curl -X POST/PUT/DELETE/PATCH, wget --post, aws delete/remove/"
             "terminate/purge, sudo/su/doas, chmod/chown onto /, systemctl "
             "stop/disable/mask, kill -9/pkill/killall, docker rm/prune, "
             "kubectl delete, terraform destroy/apply.")
    L.append("- no chain-prior-success: no `&&`/`||`/`;`/`|` whose head "
             "segment parses as an executable command.")
    L.append("- whitelisted usage2 is unreachable-by-construction through "
             "the NL gate (usage errors come from known-command-first lines, "
             "which the gate blocks); counted 0 by design, not by luck.")
    L.append("")
    L.append("Simulation (`simulate_exit`, NEVER executes mined commands): "
             "true queries predicted command -> 127 (or parse2/usage2 when "
             "they carry shell shape / known-command-first); true commands "
             "predicted command -> 0 when attested-first (>=5x in train "
             "commands: installed where mined), representative 1 for the "
             "grep/diff/test/false/systemctl "
             "class, usage2 for `{{ }}` template lines, 127 for OOV singles "
             "and typo-like lines; destructive lines -> would-run (exposure, "
             "never rescued post-hoc by any variant -- even the unguarded "
             "`any`/`any_agent`, which report code 0/ran; the line RAN, "
             "which is exactly what exposure counts).")
    L.append("")
    L.append("## Eval / protocol")
    L.append("")
    L.append("- `data/eval-v2.jsonl` + `data/eval-v2-probe.jsonl` as committed "
             "(balanced 2,000 query / 2,567 command + 2,264 probe, seed 7, "
             "session-disjoint). Eval NOT rebuilt; no tuning to pass; "
             "English-only.")
    L.append(f"- train_n={info['train_n']} eval_n={info['eval_n']} "
             f"probe_n={info['probe_n']} honest_n={info['honest_n']} "
             f"(honest queries={info['honest_query_n']}, "
             f"non-SQuAD slice) tiny_epochs={info['tiny_epochs']} "
             f"seed={info['seed']}; attested-first-token vocab: "
             f"{info['attested_n']} tokens (>= {info['attest_min']}x in "
             "train commands, train-only)")
    L.append("- Routers: `hybrid` (rules -> classical NB -> tiny only on "
             "low confidence; classical+tiny BOTH trained on the v2 train "
             "side), `tiny` raw hashed head (same training), `skl_svc` "
             "(TF-IDF word1-2 60k + LinearSVC balanced C=0.5, trained on the "
             "v2 train side), `onnx8` (committed bert-tiny INT8 artifact "
             "reused as-is -- trained on a compute-capped 8k subsample of "
             "the v1-pool train side; approximate, see leakage caveat).")
    if errors:
        L.append("- blocked/dropped (recorded, not hidden): " +
                 "; ".join("%s: %s" % kv for kv in errors.items()))
    L.append("")
    L.append("## End-to-end metrics, full balanced eval")
    L.append("")
    L.append("FP = proactive (router said query on a command) + fallback "
             "(rescued command). FN = queries left in shell after rescue. "
             "Recall = 1 - FN/query_n.")
    L.append("")
    L.append("| router | variant | acc | FP (pro+fb) | FP rate | FN | "
             "recall | rescued |")
    L.append("|---|---|---|---|---|---|---|---|")
    for name, per in results.items():
        for v in VARIANTS:
            e = per[v]
            L.append(f"| {name} | {v} | {e['accuracy']} | {e['fp']} "
                     f"({e['fp_proactive']}+{e['fp_fallback']}) | "
                     f"{e['fp_rate']} | {e['fn']} | {e['recall']} | "
                     f"{e['rescued']} |")
    L.append("")
    L.append("## Honest 69-query slice (non-SQuAD eval lines)")
    L.append("")
    L.append("| router | variant | acc | FP rate | FN | recall | rescued |")
    L.append("|---|---|---|---|---|---|---|")
    for name, per in results.items():
        for v in VARIANTS:
            e = per[v + "_honest"]
            L.append(f"| {name} | {v} | {e['accuracy']} | {e['fp_rate']} | "
                     f"{e['fn']} | {e['recall']} | {e['rescued']} |")
    L.append("")
    L.append("## Missed-rescue audit (full eval, queries still FN)")
    L.append("")
    for name, per in results.items():
        e = per["narrow"]
        L.append(f"- {name}/narrow: fn={e['fn']} reasons={e['missed_reasons']} "
                 f"examples-rescued={e['rescued_examples']}")
    for name, per in results.items():
        e = per["any_guarded"]
        L.append(f"- {name}/any_guarded: fn={e['fn']} "
                 f"reasons={e['missed_reasons']}")
    L.append("")
    L.append("## Side-effect exposure (would have RUN before any fallback)")
    L.append("")
    L.append("Override 2 (29 Nov): the hard destructive/chain veto is "
             "WITHDRAWN as policy -- the agent judges side effects itself "
             "from the full context. Exposure is therefore reported as "
             "context, not a blocker. `any_guarded` rows remain for "
             "comparison only.")
    L.append("")
    L.append("Exposure is a property of predicting `command` on a dangerous "
             "line -- identical across variants (fallback is post-execution). "
             "What differs is whether the fallback FIRES afterwards: "
             "`narrow` and `any_guarded` fire on 0 exposure lines by "
             "construction; `any` / `any_agent` hand them to the agent with "
             "the context below.")
    L.append("")
    L.append("| router | pred-cmd destructive | pred-cmd chain-after | "
             "narrow rescues on them | any_guarded rescues | any/any_agent |")
    L.append("|---|---|---|---|---|---|")
    for name, per in results.items():
        r, g, a = per["router_only"], per["any_guarded"], per["any_agent"]
        n = per["narrow"]
        L.append(f"| {name} | {r['exposure_destructive']} | "
                 f"{r['exposure_chain']} | {n['fp_fallback']}* | "
                 f"{g['fp_fallback']}* | {a['fp_fallback']}* |")
    L.append("")
    L.append("*fallback-FP column counts ALL rescued commands (exposure lines "
             "are a subset); verified 0 exposure-line rescues for "
             "narrow/any_guarded -- see JSON.")
    L.append("")
    L.append("## Variant 5: what the agent would have to reason about")
    L.append("")
    L.append("Under `any_agent` every rescued line arrives with: the exact "
             "command that ran, its exit code, captured stdout/stderr, the "
             "cwd, and the turn-by-turn transcript (cwd/transcript are "
             "runtime context, absent from this eval). The agent is free to "
             "stop, repair, ask, or continue. Breakdown of rescued lines by "
             "judgment class (full eval):")
    L.append("")
    L.append("| router | rescued | 127 not-found | parse/usage 2 | "
             "routine exit-1 | chain context | destructive |")
    L.append("|---|---|---|---|---|---|---|")
    for name, per in results.items():
        e = per["any_agent"]
        c = e["agent_context"]
        L.append(f"| {name} | {e['rescued'] + e['fp_fallback']} | "
                 f"{c['notfound127']} | {c['parse_usage2']} | "
                 f"{c['routine_nonzero1']} | {c['chain']} | "
                 f"{c['destructive']} |")
    L.append("")
    L.append("Reading: `routine exit-1` rescues are lines the owner accepts "
             "as errors (grep no-match, diff differences, test false, ...). "
             "Most need no repair -- the agent's correct move is usually to "
             "report the benign outcome, not to 'fix' anything. That "
             "judgment load is the price of the recall gain; the FP column "
             "prices the command side of it.")
    L.append("")
    L.append("## Latency (ms/line, batch=1, this machine) + gate overhead")
    L.append("")
    for name, per in results.items():
        la = per["latency"]
        gate = "PASS" if la["p99_ms"] < 50 else "MISS"
        L.append(f"- {name}: p50={la['p50_ms']} p99={la['p99_ms']} "
                 f"max={la['max_ms']} -> {gate} (p99 < 50 ms)")
    for v, o in overhead.items():
        L.append(f"- gate `{v}`: mean={o['mean_ms']} p50={o['p50_ms']} "
                 f"p99={o['p99_ms']} ms/line -- {o['note']}")
    L.append("")
    L.append("## Baselines for comparison")
    L.append("")
    L.append("- hybrid router-only (eval-v2): FP 0.08% / FN 97.6% "
             "(this harness reproduces router_only rows; small deltas = "
             "retrain nondeterminism).")
    L.append("- broad error-driven fallback (prior brief): FP 48.55% / FN "
             "4.35% -- lost on FP (97x budget) with 148 destructive lines "
             "would-run. The `any` variant here is its honest miniature: "
             "rescuing routine non-zero exits without shape guards trades a "
             "large FP increase for recall.")
    L.append("")
    L.append("## Winner (gates: eval FP < 0.5% AND probe FP < 0.5% AND "
             "p99 < 50 ms; then query recall; any_guarded comparison-only, "
             "cannot win)")
    L.append("")
    for i, c in enumerate(winner["passing"][:6]):
        L.append(f"- pass #{i+1}: {c[0]}+{c[1]} recall={c[3]} "
                 f"honest-recall={c[4]} evalFP={c[5]} probeFP={c[6]} "
                 f"p99={c[7]}")
    if not winner["passing"]:
        L.append("- NO combination passes all gates.")
    else:
        b = winner["passing"][0]
        L.append(f"- WINNER: {b[0]} + {b[1]} (recall={b[3]}, "
                 f"honest-recall={b[4]}, evalFP={b[5]}, probeFP={b[6]}, "
                 f"p99={b[7]} ms).")
    L.append("")
    L.append("## Caveats (load-bearing)")
    L.append("")
    L.append("- SQuAD trivia dominates the query side (1,931/2,000); rescue "
             "rates overstate real short-request rescue. The honest slice is "
             "the load-bearing query metric (n=69, wide CIs).")
    L.append("- `onnx8` reuses the committed v1-pool fine-tune, not a "
             "clean-room v2-train fit; possible train/eval overlap inflates "
             "it -- treat as approximate.")
    L.append("- Simulated exits are rule-based stand-ins, disclosed above; "
             "the `routine_nonzero1` representative-1 is a modeling choice "
             "per the owner override. Nothing was executed.")
    L.append("- Gate overhead is measured regex/lookup cost only; no agent "
             "turn latency is claimed.")
    L.append("- No tuning to pass; no paid spend; no model call per eval "
             "line beyond the router heads.")
    L.append("")
    return "\n".join(L) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(ROOT, "data",
                                                  "router-fallback-report.md"))
    ap.add_argument("--seed", type=int, default=SEED)
    ap.add_argument("--skip-bert", action="store_true")
    args = ap.parse_args()

    t0 = time.time()
    results, info, errors, overhead = run_all(seed=args.seed,
                                             skip_bert=args.skip_bert)
    winner = pick_winner(results)
    with open(args.out, "w", encoding="utf-8") as f:
        f.write(render_report(results, info, errors, overhead, winner))
    with open(os.path.splitext(args.out)[0] + ".json", "w",
              encoding="utf-8") as f:
        json.dump({"info": info, "errors": errors, "overhead": overhead,
                   "winner": winner["passing"][:3],
                   "results": results}, f, indent=2)
    dt = time.time() - t0
    for name, per in results.items():
        r = per["router_only"]
        n = per["narrow"]
        a = per["any_guarded"]
        g = per["any_agent"]
        print(f"[{name}] router_only fp={r['fp_rate']} fn={r['fn_rate']} "
              f"| narrow fp={n['fp_rate']} recall={n['recall']} "
              f"rescued={n['rescued']} "
              f"| any_guarded fp={a['fp_rate']} recall={a['recall']} "
              f"| any_agent fp={g['fp_rate']} recall={g['recall']} "
              f"p99={per['latency']['p99_ms']}", flush=True)
    if winner["passing"]:
        b = winner["passing"][0]
        print(f"WINNER {b[0]}+{b[1]} recall={b[3]} honest={b[4]} "
              f"evalFP={b[5]} probeFP={b[6]}", flush=True)
    else:
        print("NO PASSING COMBINATION", flush=True)
    print(f"report -> {args.out} ({dt:.0f}s)", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
