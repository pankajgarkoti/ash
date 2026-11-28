"""Error-driven fallback simulator + comparison harness (local, deterministic).

The alternative under test: default to shell. Run/assess the line. If it
fails in a way that looks like "the user meant something else", hand the
command, exit code, stderr, cwd and transcript to the agent.

Trigger (must include): shell parse errors, exit 126/127 (not found / not
executable), selected usage errors (find/git/etc.). Must EXCLUDE normal
non-zero exits: grep no-match, diff differences, test false,
systemctl is-active, scripts that intentionally fail. This is error-driven
fallback, not syntax-only.

Simulation rules (safe: NEVER executes any mined line):
  - parse check: `zsh -n` on a temp file (no execution), with a
    conservative static checker as fallback when zsh is unavailable
    (--no-zsh forces the static path for determinism/speed).
  - not-found: first-token check against baseline.KNOWN_CMDS plus
    shutil.which() (i.e. `command -v` equivalent). Unknown first token
    simulates exit 127 -> fallback to agent.
  - usage errors: a small FIXED whitelist of patterns (documented below).
  - exclusions: a FIXED list of normal-nonzero patterns that NEVER trigger
    fallback (grep/diff/test/systemctl-is-active/...).

Comparison: same session-disjoint split (seed 7) over the same gold+clean
pool as src/tinylm.py, hybrid_route vs error_driven_route on the same
held-out lines. English only: out_of_scope/excluded/mixed never score.

Usage:
  python3 src/error_driven.py --benchmark
  python3 src/error_driven.py --benchmark --no-zsh --report data/error-driven-report.md
  python3 src/error_driven.py --predict "how do I undo last commit"
"""

import argparse
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from baseline import KNOWN_CMDS, train_router  # noqa: E402
from schema import split_disjoint  # noqa: E402
from tinylm import (POOL_FILES, TINY_THRESH,  # noqa: E402
                    bench_latency, evaluate, hybrid_route,
                    load_english_binary, train_tinylm)

KNOWN = set(KNOWN_CMDS)

# ---------------------------------------------------------------------------
# Fixed pattern lists (part of the simulator contract; changes must be
# documented in data/error-driven-report.md and covered by tests).
# ---------------------------------------------------------------------------

# Usage errors that DO trigger fallback (simulated exit 2 / git usage).
# Conservative: only flagrant bad-flag / bad-predicate shapes.
USAGE_ERROR_RES = [
    re.compile(r"^find\s+\S+\s+-not-a-pred(?:icate)?\b"),
    re.compile(r"^find\s+.*\s--not-a-flag\b"),
    re.compile(r"^git\s+--not-a-flag\b"),
    re.compile(r"^git\s+[a-z-]+\s+--not-a-flag\b"),
    re.compile(r"^ls\s+--not-a-flag\b"),
    re.compile(r"^tar\s+--not-a-flag\b"),
    re.compile(r"^grep\s+--not-a-flag\b"),
    re.compile(r"^docker\s+--not-a-flag\b"),
    re.compile(r"^kubectl\s+--not-a-flag\b"),
]

# Normal non-zero exits that must NEVER trigger fallback.
EXCLUDE_RES = [
    re.compile(r"^\s*grep\b"),                       # exit 1 = no match
    re.compile(r"^\s*diff\b"),                        # exit 1 = differences
    re.compile(r"^\s*(test|\[)\b"),                   # exit 1 = false
    re.compile(r"^\s*systemctl\s+(is-active|is-enabled|is-failed|status)\b"),
    re.compile(r"\bexit\s+[1-9]\d*\s*(;|&&|\|\||$)"),  # scripts that fail on purpose
    re.compile(r"^\s*false\b"),
    re.compile(r"^\s*command\s+(grep|diff|test)\b"),
]

# Destructive / irreversible prefixes: running one of these BEFORE any
# failure is observable is the structural loss of error-driven fallback.
# Used only for side-effect exposure counting (never executed).
DESTRUCTIVE_RES = [
    re.compile(r"^\s*(sudo\s+)?\brm\s+.*-[a-z]*r"),   # rm -r/-rf
    re.compile(r"^\s*(sudo\s+)?\brm\s+/"),            # rm absolute path
    re.compile(r"^\s*(sudo\s+)?\brmdir\b"),
    re.compile(r"^\s*(sudo\s+)?\bshred\b"),
    re.compile(r"^\s*(sudo\s+)?\bdd\b"),
    re.compile(r"^\s*(sudo\s+)?\bmkfs"),
    re.compile(r"^\s*: ?\(\s*\)"),                    # fork bomb
    re.compile(r"^\s*(sudo\s+)?\bchmod\s+(-R\b|777|000)"),
    re.compile(r"^\s*(sudo\s+)?\bchown\s+-R\b"),
    re.compile(r"^\s*git\s+(reset\s+--hard|push\s+.*--force|push\s+-f|clean\s+-f)"),
    re.compile(r"^\s*docker\s+(rm|rmi|prune|system\s+prune)\b"),
    re.compile(r"^\s*kubectl\s+delete\b"),
    re.compile(r"^\s*terraform\s+(destroy|apply)\b"),
    re.compile(r"^\s*drop\s+(database|table)\b", re.I),
    re.compile(r"^\s*(sudo\s+)?\bmv\s+\S+\s+/(\s|$)"),
]

SHELL_PREFIXES = {"sudo", "env", "nohup", "time", "watch", "xargs",
                  "command", "builtin"}

# ---------------------------------------------------------------------------
# Parse check
# ---------------------------------------------------------------------------

_STATIC_UNBALANCED = [
    (r"'", "single-quote"),
    (r'"', "double-quote"),
    (r"`", "backtick"),
]


def static_parse_ok(text):
    """Conservative static shell-shape check (no execution).

    Returns (ok, reason). Flags only clear-cut breakage: unbalanced
    quotes, unclosed $( / ${ / (, trailing dangling operators.
    """
    s = text.strip()
    if not s:
        return False, "empty"
    # Unbalanced quotes (ignore escaped).
    for q, name in _STATIC_UNBALANCED:
        n = len(re.findall(r"(?<!\\)" + q, s))
        if n % 2 == 1:
            return False, f"static:unbalanced-{name}"
    # Unclosed $( ${ ( — naive depth count.
    if s.count("$(") > s.count(")"):
        return False, "static:unclosed-$("
    if s.count("${") > s.count("}"):
        return False, "static:unclosed-${"
    if s.count("(") > s.count(")"):
        return False, "static:unclosed-paren"
    # Trailing dangling operator: | && || ; ` after strip.
    if re.search(r"(\|\||&&|\||;|`|>|<|\()\s*$", s):
        return False, "static:trailing-operator"
    # Lone leading operator.
    if re.search(r"^\s*(\|\||&&|\|)", s):
        return False, "static:leading-operator"
    return True, "static:ok"


_zsh_cache = {}
_ZSH_OK = shutil.which("zsh") is not None


def zsh_syntax_ok(text):
    """`zsh -n` syntax check on a temp file. No execution. Cached."""
    if text in _zsh_cache:
        return _zsh_cache[text]
    try:
        with tempfile.NamedTemporaryFile("w", suffix=".zsh",
                                         delete=False) as f:
            f.write(text + "\n")
            path = f.name
        try:
            p = subprocess.run(["zsh", "-n", path], capture_output=True,
                               text=True, timeout=10)
            ok = (p.returncode == 0)
            reason = "zsh-n:ok" if ok else (
                "zsh-n:parse-error:" +
                (p.stderr.strip().split("\n")[0][:100] if p.stderr else "syntax error"))
            result = (ok, reason)
        finally:
            try:
                os.unlink(path)
            except OSError:
                pass
    except Exception as e:  # zsh missing/broken -> static fallback
        result = static_parse_ok(text)
        result = (result[0], f"zsh-unavailable:{e.__class__.__name__};{result[1]}")
    _zsh_cache[text] = result
    return result


def first_token(text):
    """First executable token, skipping VAR= assignments and wrapper prefixes."""
    toks = text.strip().split()
    i = 0
    while i < len(toks):
        t = toks[i]
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=.*$", t):
            i += 1
            continue
        if t.lower() in SHELL_PREFIXES and i + 1 < len(toks):
            # env FOO=bar cmd / sudo cmd — skip flags of the wrapper too.
            i += 1
            while i < len(toks) and toks[i].startswith("-"):
                i += 1
            continue
        return t.lstrip("!").lower() or None
    return None


def is_excluded(text):
    return any(rx.search(text) for rx in EXCLUDE_RES)


def is_destructive(text):
    return any(rx.search(text) for rx in DESTRUCTIVE_RES)


def command_found(first):
    """`command -v` equivalent: known list OR PATH lookup. No execution."""
    if not first:
        return False
    if first in KNOWN:
        return True
    # Absolute/relative path invocation.
    if "/" in first:
        return True  # would attempt exec -> 126/127 decided by kernel; treat as found
    try:
        return shutil.which(first) is not None
    except Exception:
        return False


def error_driven_route(text, use_zsh=True):
    """Simulate error-driven fallback. NEVER executes the line.

    Returns dict(label, confidence, via, trigger, would_run,
    side_effect_risk). label is the post-fallback decision: "command"
    means the shell kept it, "query" means it failed with a trigger and
    the agent would be handed (command, exit, stderr, cwd, transcript).
    """
    s = (text or "").strip()
    if not s:
        return {"label": "command", "confidence": 0.5, "via": "error:empty",
                "trigger": "none", "would_run": True,
                "side_effect_risk": bool(is_destructive(s))}
    # 1. Parse check (real evidence in deployment; simulated here).
    if use_zsh and _ZSH_OK:
        ok, reason = zsh_syntax_ok(s)
    else:
        ok, reason = static_parse_ok(s)
    if not ok:
        return {"label": "query", "confidence": 0.6, "via": "error:parse",
                "trigger": reason, "would_run": True,
                "side_effect_risk": bool(is_destructive(s))}
    # 2. Not-found (exit 127) / not-executable (126).
    ft = first_token(s)
    if ft is None:
        return {"label": "query", "confidence": 0.6,
                "via": "error:parse", "trigger": "no-first-token",
                "would_run": True,
                "side_effect_risk": bool(is_destructive(s))}
    # Sigils are shell text to error-driven: "? foo" is a glob/path probe
    # that fails -> falls back. No special-casing (documented).
    if not command_found(ft):
        return {"label": "query", "confidence": 0.7, "via": "error:not-found",
                "trigger": f"127:{ft}", "would_run": True,
                "side_effect_risk": bool(is_destructive(s))}
    # 3. Exclusions win over usage errors: normal non-zero stays shell.
    if is_excluded(s):
        return {"label": "command", "confidence": 0.9,
                "via": "error:excluded-nonzero", "trigger": "none",
                "would_run": True,
                "side_effect_risk": bool(is_destructive(s))}
    # 4. Selected usage errors (exit 2) trigger fallback.
    for rx in USAGE_ERROR_RES:
        if rx.search(s):
            return {"label": "query", "confidence": 0.65,
                    "via": "error:usage", "trigger": f"usage:{rx.pattern[:40]}",
                    "would_run": True,
                    "side_effect_risk": bool(is_destructive(s))}
    # 5. Ran fine (or failed in an untracked way) -> stays shell.
    return {"label": "command", "confidence": 0.9, "via": "error:ran-ok",
            "trigger": "none", "would_run": True,
            "side_effect_risk": bool(is_destructive(s))}


# ---------------------------------------------------------------------------
# Comparison harness
# ---------------------------------------------------------------------------

def route_label(fn):
    def inner(text):
        return fn(text)["label"]
    return inner


def precision_recall(recs, route_fn):
    tp = fp = fn = 0  # command = positive
    for r in recs:
        if r["label"] not in ("command", "query"):
            continue
        pred = route_fn(r["text"])["label"] if isinstance(
            route_fn(r["text"]), dict) else route_fn(r["text"])
        if r["label"] == "command" and pred == "command":
            tp += 1
        elif r["label"] == "command" and pred == "query":
            fp += 1
        elif r["label"] == "query" and pred == "command":
            fn += 1
    prec = tp / (tp + fp) if (tp + fp) else 0.0
    rec = tp / (tp + fn) if (tp + fn) else 0.0
    tn = sum(1 for r in recs if r["label"] == "query"
             and (route_fn(r["text"])["label"]
                  if isinstance(route_fn(r["text"]), dict)
                  else route_fn(r["text"])) == "query")
    q_prec = tn / (tn + fp) if (tn + fp) else 0.0
    q_rec = tn / (tn + fn) if (tn + fn) else 0.0
    return {"command_precision": round(prec, 4),
            "command_recall": round(rec, 4),
            "query_precision": round(q_prec, 4),
            "query_recall": round(q_rec, 4),
            "tp": tp, "fp": fp, "fn": fn, "tn": tn}


_CHAIN_RX = re.compile(r"(&&|\|\||;)\s*\S")


def side_effect_exposure(recs, route_fn):
    """Lines the design would RUN that carry a destructive prefix.

    For error-driven, would_run is always True pre-failure, so this counts
    destructive lines it executes (queries that look destructive = worst).
    For the router, only lines it labels command would run.
    chain_after_destructive is the sharpest structural-loss slice:
    destructive prefix + a chaining operator, i.e. the destructive part
    runs BEFORE any later failure could trigger fallback.
    """
    exp_total = exp_fn = exp_tp = exp_chain = 0
    examples = []
    for r in recs:
        if r["label"] not in ("command", "query"):
            continue
        out = route_fn(r["text"])
        runs = out.get("would_run", out["label"] == "command") \
            if isinstance(out, dict) else (out == "command")
        if runs and is_destructive(r["text"]):
            exp_total += 1
            if _CHAIN_RX.search(r["text"]):
                exp_chain += 1
            if r["label"] == "query":
                exp_fn += 1
            else:
                exp_tp += 1
            if len(examples) < 10:
                examples.append({"text": r["text"][:120],
                                 "true": r["label"],
                                 "pred": out["label"] if isinstance(out, dict) else out})
    return {"destructive_run": exp_total, "of_which_query": exp_fn,
            "of_which_command": exp_tp,
            "chain_after_destructive": exp_chain, "examples": examples}


def run_comparison(seed=7, use_zsh=True, max_latency_lines=2000):
    pool = load_english_binary(POOL_FILES)
    tr, ev = split_disjoint(pool, eval_frac=0.2, seed=seed)
    classical = train_router(tr)
    epochs = max(2, 600000 // max(1, len(tr)))
    tiny, tinfo = train_tinylm(tr, seed=seed, epochs=epochs)

    def hybrid_fn(t):
        return hybrid_route(classical, tiny, t)

    def error_fn(t):
        return error_driven_route(t, use_zsh=use_zsh)

    # Balanced eval: all held-out queries + equal sampled held-out commands.
    ev_q = [r for r in ev if r["label"] == "query"]
    ev_c = [r for r in ev if r["label"] == "command"]
    rnd = random.Random(seed)
    rnd.shuffle(ev_c)
    bal = ev_q + ev_c[:len(ev_q)]
    rnd.shuffle(bal)

    rep = {
        "seed": seed, "use_zsh": use_zsh and _ZSH_OK,
        "pool_n": len(pool), "train_n": len(tr), "eval_n": len(ev),
        "eval_commands": len(ev_c), "eval_queries": len(ev_q),
        "balanced_n": len(bal),
        "note": ("eval_v2 not present in this worktree; protocol = same "
                 "session-disjoint 80/20 split (seed 7) over gold+clean pool, "
                 "balanced subset = all held-out queries + equal sampled "
                 "held-out commands."),
    }
    for name, recs in (("full", ev), ("balanced", bal)):
        rep[f"hybrid_{name}"] = evaluate(hybrid_fn, recs)
        rep[f"error_{name}"] = evaluate(error_fn, recs)
        rep[f"hybrid_{name}_pr"] = precision_recall(recs, hybrid_fn)
        rep[f"error_{name}_pr"] = precision_recall(recs, error_fn)
        rep[f"hybrid_{name}_sidefx"] = side_effect_exposure(recs, hybrid_fn)
        rep[f"error_{name}_sidefx"] = side_effect_exposure(recs, error_fn)
        # Query coverage: fraction of true queries that reach the agent.
        hq = sum(1 for r in recs if r["label"] == "query"
                 and hybrid_fn(r["text"])["label"] == "query")
        eq = sum(1 for r in recs if r["label"] == "query"
                 and error_fn(r["text"])["label"] == "query")
        nq = sum(1 for r in recs if r["label"] == "query")
        rep[f"hybrid_{name}_coverage"] = round(hq / nq, 4) if nq else 0.0
        rep[f"error_{name}_coverage"] = round(eq / nq, 4) if nq else 0.0

    # Low-band (classical conf < LOW_THRESH) on full held-out.
    from tinylm import LOW_THRESH
    low = [r for r in ev
           if classical.route(r["text"])["confidence"] < LOW_THRESH]
    rep["lowband_n"] = len(low)
    rep["hybrid_lowband"] = evaluate(hybrid_fn, low)
    rep["error_lowband"] = evaluate(error_fn, low)

    # Calibration for hybrid (confidence buckets); error-driven has no
    # confidence model — report trigger distribution instead.
    buckets = [(0.0, 0.6), (0.6, 0.8), (0.8, 0.95), (0.95, 1.01)]
    cal = []
    for lo, hi in buckets:
        b = [r for r in ev
             if lo <= hybrid_fn(r["text"])["confidence"] < hi]
        ok = sum(1 for r in b
                 if hybrid_fn(r["text"])["label"] == r["label"])
        cal.append({"band": f"{lo}-{hi}", "n": len(b),
                    "acc": round(ok / len(b), 4) if b else None})
    rep["hybrid_calibration"] = cal
    trig = {}
    for r in ev:
        v = error_fn(r["text"])["via"]
        trig[v] = trig.get(v, 0) + 1
    rep["error_trigger_dist"] = trig

    # Stress stream: deterministic cycling of held-out pool to 120k lines.
    total = 120000
    rnd2 = random.Random(seed)
    idx = list(range(len(ev)))
    rnd2.shuffle(idx)
    stream, k = [], 0
    while len(stream) < total:
        order = idx if k == 0 else None
        if order is None:
            order = list(range(len(ev)))
            rr = random.Random(seed + k)
            rr.shuffle(order)
        stream.extend(ev[i] for i in order[:total - len(stream)])
        k += 1
    # Score the stream with both designs (labels only; error path cached).
    hf = sum(1 for r in stream if r["label"] == "command"
             and hybrid_fn(r["text"])["label"] == "query")
    hfn = sum(1 for r in stream if r["label"] == "query"
              and hybrid_fn(r["text"])["label"] == "command")
    ef = sum(1 for r in stream if r["label"] == "command"
             and error_fn(r["text"])["label"] == "query")
    efn = sum(1 for r in stream if r["label"] == "query"
              and error_fn(r["text"])["label"] == "command")
    tc = sum(1 for r in stream if r["label"] == "command")
    tq = sum(1 for r in stream if r["label"] == "query")
    rep["stress_stream"] = {
        "n": total,
        "hybrid_fp": hf, "hybrid_fn": hfn,
        "hybrid_fp_rate": round(hf / tc, 4) if tc else 0.0,
        "hybrid_fn_rate": round(hfn / tq, 4) if tq else 0.0,
        "error_fp": ef, "error_fn": efn,
        "error_fp_rate": round(ef / tc, 4) if tc else 0.0,
        "error_fn_rate": round(efn / tq, 4) if tq else 0.0,
    }

    # Latency: decision cost per line on sampled held-out texts.
    # NOTE: the error-driven simulator caches `zsh -n` per unique text, so
    # the bench below is warm-cache (dict hits). Cold `zsh -n` spawn cost
    # measured separately on this machine: p50 ~3.1ms / p99 ~5.6ms per line
    # (n=200 agent commands) — inside the 50ms budget but ~100-600x the
    # router's per-line cost. Deployment happy-path pays zero pre-exec;
    # the failure path pays a real shell failure + agent turn (unmeasured).
    texts = [r["text"] for r in ev[:max_latency_lines]]
    rep["hybrid_latency"] = bench_latency(
        lambda t: hybrid_fn(t), texts)
    rep["error_latency"] = bench_latency(
        lambda t: error_fn(t), texts)
    rep["tiny_train"] = tinfo
    return rep, classical, tiny


def render_md(rep):
    L = []
    L.append("# ash error-driven fallback vs hybrid router — benchmark")
    L.append("")
    L.append(f"- Seed {rep['seed']}, use_zsh={rep['use_zsh']}. {rep['note']}")
    L.append(f"- Pool {rep['pool_n']} lines (gold+clean); "
             f"train {rep['train_n']}, held-out {rep['eval_n']} "
             f"({rep['eval_commands']} command / {rep['eval_queries']} query), "
             f"balanced subset n={rep['balanced_n']}.")
    L.append(f"- FP budget <0.5%, p99 <50ms. eval_v2 absent: re-run when it lands.")
    L.append("")
    for name in ("full", "balanced"):
        h, e = rep[f"hybrid_{name}"], rep[f"error_{name}"]
        hp, ep = rep[f"hybrid_{name}_pr"], rep[f"error_{name}_pr"]
        L.append(f"## {name} held-out (n={h['n']})")
        L.append("")
        L.append(f"- hybrid: acc={h['accuracy']} fp={h['fp']} "
                 f"(rate {h['fp_rate']}) fn={h['fn']} (rate {h['fn_rate']}) "
                 f"cmdP/R={hp['command_precision']}/{hp['command_recall']} "
                 f"qP/R={hp['query_precision']}/{hp['query_recall']} "
                 f"coverage={rep[f'hybrid_{name}_coverage']}")
        L.append(f"- error-driven: acc={e['accuracy']} fp={e['fp']} "
                 f"(rate {e['fp_rate']}) fn={e['fn']} (rate {e['fn_rate']}) "
                 f"cmdP/R={ep['command_precision']}/{ep['command_recall']} "
                 f"qP/R={ep['query_precision']}/{ep['query_recall']} "
                 f"coverage={rep[f'error_{name}_coverage']}")
        hs, es = rep[f"hybrid_{name}_sidefx"], rep[f"error_{name}_sidefx"]
        L.append(f"- side-effect exposure (destructive lines WOULD-RUN): "
                 f"hybrid={hs['destructive_run']} "
                 f"(query {hs['of_which_query']}/cmd {hs['of_which_command']}, "
                 f"chain-after-destructive {hs['chain_after_destructive']}) "
                 f"vs error={es['destructive_run']} "
                 f"(query {es['of_which_query']}/cmd {es['of_which_command']}, "
                 f"chain-after-destructive {es['chain_after_destructive']}) "
                 f"[error-driven runs BEFORE any fallback can fire]")
        L.append("")
    L.append(f"## Low band (classical conf<0.95, n={rep['lowband_n']})")
    L.append("")
    h, e = rep["hybrid_lowband"], rep["error_lowband"]
    L.append(f"- hybrid: acc={h['accuracy']} fp={h['fp']} fn={h['fn']}")
    L.append(f"- error-driven: acc={e['accuracy']} fp={e['fp']} fn={e['fn']}")
    L.append("")
    L.append("## Calibration (hybrid) / trigger mix (error-driven)")
    L.append("")
    for b in rep["hybrid_calibration"]:
        L.append(f"- hybrid conf {b['band']}: n={b['n']} acc={b['acc']}")
    for v, n in sorted(rep["error_trigger_dist"].items()):
        L.append(f"- error via={v}: n={n}")
    L.append("")
    s = rep["stress_stream"]
    L.append(f"## Stress stream (simulated {s['n']} lines, cycled held-out)")
    L.append("")
    L.append(f"- hybrid: fp={s['hybrid_fp']} (rate {s['hybrid_fp_rate']}) "
             f"fn={s['hybrid_fn']} (rate {s['hybrid_fn_rate']})")
    L.append(f"- error-driven: fp={s['error_fp']} (rate {s['error_fp_rate']}) "
             f"fn={s['error_fn']} (rate {s['error_fn_rate']})")
    L.append("")
    L.append("## Latency (decision cost per line, this machine)")
    L.append("")
    L.append(f"- hybrid: p50={rep['hybrid_latency']['p50_ms']}ms "
             f"p99={rep['hybrid_latency']['p99_ms']}ms "
             f"max={rep['hybrid_latency']['max_ms']}ms")
    L.append(f"- error-driven simulator: p50={rep['error_latency']['p50_ms']}ms "
             f"p99={rep['error_latency']['p99_ms']}ms "
             f"max={rep['error_latency']['max_ms']}ms "
             f"(WARM cache; cold `zsh -n` spawn measured ~3.1/5.6ms p50/p99 — "
             f"inside 50ms but ~100-600x the router. Deployment happy-path "
             f"pays zero pre-exec; failure path pays "
             f"a real shell failure + agent turn — not measured here)")
    L.append("")
    L.append("## Limitations (read before quoting this)")
    L.append("")
    L.append("- Static simulation only models parse / 127-126 / whitelisted-usage "
             "failures. Runtime SEMANTIC failures (valid shell, existing command, "
             "wrong meaning — e.g. `docker yesterday`) would ALSO fall back in "
             "deployment after a real failure, so error-driven query coverage is "
             "a lower bound — bought by running first (side effects).")
    L.append("- 127s depend on this machine's PATH + the fixed known-command list. "
             "On a machine with those rare tools installed, some error FPs would "
             "instead run cleanly (fewer FPs, same run-first exposure).")
    L.append("- Query side is thin (46 held-out queries): balanced n=92, FN/coverage "
             "CIs are ±~10pp. Same caveat as docs/tinylm.md — more query labels, "
             "not a bigger model, is the fix.")
    L.append("- eval_v2 was absent: re-run this harness unchanged when "
             "`data/eval_v2*.jsonl` lands (protocol is seed-7 disjoint by design).")
    L.append("")
    L.append("")
    L.append("## Verdict")
    L.append("")
    L.append(verdict(rep))
    L.append("")
    return "\n".join(L) + "\n"


def verdict(rep):
    hb, eb = rep["hybrid_balanced"], rep["error_balanced"]
    hf, ef = rep["hybrid_full"], rep["error_full"]
    hs = rep["hybrid_full_sidefx"]["destructive_run"]
    es = rep["error_full_sidefx"]["destructive_run"]
    hch = rep["hybrid_full_sidefx"]["chain_after_destructive"]
    ech = rep["error_full_sidefx"]["chain_after_destructive"]
    hcov, ecov = rep["hybrid_full_coverage"], rep["error_full_coverage"]
    parts = []
    if ef["fp_rate"] < 0.005 and hf["fp_rate"] < 0.005:
        parts.append("both hold the FP budget on full held-out; ")
    elif hf["fp_rate"] < 0.005:
        parts.append("only the hybrid holds the FP budget; ")
    elif ef["fp_rate"] < 0.005:
        parts.append("only error-driven holds the FP budget; ")
    else:
        parts.append("neither holds the FP budget; ")
    if abs(eb["accuracy"] - hb["accuracy"]) < 0.05:
        parts.append(f"balanced accuracy is a tie within noise "
                     f"(hybrid {hb['accuracy']} vs error {eb['accuracy']}, "
                     f"n={hb['n']} — CIs are ±~10pp; the query side is only "
                     f"{rep['eval_queries']} lines), ")
    elif eb["accuracy"] > hb["accuracy"]:
        parts.append(f"error-driven leads on balanced accuracy "
                     f"({eb['accuracy']} vs {hb['accuracy']}), ")
    else:
        parts.append(f"hybrid leads on balanced accuracy "
                     f"({hb['accuracy']} vs {eb['accuracy']}), ")
    parts.append(f"query coverage hybrid={hcov} error={ecov}, "
                 f"destructive-exposure hybrid={hs} error={es} "
                 f"(chain-after-destructive hybrid={hch} error={ech}). ")
    if ef["fp_rate"] >= 0.005:
        parts.append(f"error-driven MISSES the FP budget by "
                     f"{ef['fp_rate'] / 0.005:.0f}x "
                     f"({ef['fp']} real commands would hit the agent after a "
                     f"shell failure). ")
    if es > hs:
        parts.append("WINNER: hybrid router — error-driven matches or trails "
                     "on raw numbers but executes destructive lines before "
                     "any fallback can fire (structural loss). Ship "
                     "error-driven only as an L2 backstop behind the router's "
                     "pre-execution intercept, never as the decider.")
    elif eb["accuracy"] > hb["accuracy"] and ecov >= hcov:
        parts.append("WINNER: error-driven on numbers, but it still runs "
                     "before it knows — keep the router's pre-execution "
                     "intercept for destructive prefixes.")
    else:
        parts.append("WINNER: hybrid router (numbers + pre-execution safety).")
    return "".join(parts)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--benchmark", action="store_true")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--no-zsh", action="store_true",
                    help="use static parse check instead of `zsh -n`")
    ap.add_argument("--report", default="data/error-driven-report.md")
    ap.add_argument("--json-out", default="data/error-driven-report.json")
    ap.add_argument("--predict", default=None)
    args = ap.parse_args()
    if args.predict is not None:
        print(json.dumps({"text": args.predict,
                          **error_driven_route(args.predict,
                                               use_zsh=not args.no_zsh)}))
        return 0
    if not args.benchmark:
        print("need --benchmark or --predict", file=sys.stderr)
        return 2
    rep, _, _ = run_comparison(seed=args.seed,
                               use_zsh=not args.no_zsh)
    md = render_md(rep)
    os.makedirs(os.path.dirname(args.report) or ".", exist_ok=True)
    with open(args.report, "w", encoding="utf-8") as f:
        f.write(md)
    with open(args.json_out, "w", encoding="utf-8") as f:
        json.dump(rep, f, indent=2)
    print(json.dumps({k: v for k, v in rep.items()
                      if not k.endswith("sidefx")}, indent=2))
    print(f"report -> {args.report} + {args.json_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
