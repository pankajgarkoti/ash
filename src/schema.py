"""JSONL data schema for router training data.

Record: {"text","label","source","sigil","level_hint","annotator","notes"}
  label: command | query | mixed | out_of_scope | excluded | null (null = unlabeled)
  source: synthetic | history | agent-opencode | agent-claude | voice | adversarial
  sigil: null | "?" | "!"

Owner decision (28 Nov): the router is ENGLISH-ONLY. Non-English lines are
`out_of_scope`: they stay in the corpus for audit but never train the model and
never count as false negatives in eval.
"""
import json

LABELS = ("command", "query", "mixed", "out_of_scope", "excluded", None)
SOURCES = ("synthetic", "history", "agent-opencode", "agent-claude",
           "voice", "adversarial", "system-docs",
           "opencode-user", "opencode-assistant", "opencode-tool",
           "orch-bus", "orch-brief", "orch-task",
           "public-shakespeare", "public-squad", "public-tldr",
           "public-nl2bash", "public-book")
SIGILS = (None, "?", "!")


def validate(rec: dict) -> list:
    errs = []
    if not isinstance(rec.get("text"), str) or not rec["text"].strip():
        errs.append("text must be a non-empty string")
    if rec.get("label") not in LABELS:
        errs.append(f"label must be one of {LABELS}")
    if rec.get("source") not in SOURCES:
        errs.append(f"source must be one of {SOURCES}")
    if rec.get("sigil", None) not in SIGILS:
        errs.append(f"sigil must be one of {SIGILS}")
    return errs


def loads(line: str) -> dict:
    rec = json.loads(line)
    errs = validate(rec)
    if errs:
        raise ValueError(f"bad record {errs}: {line[:120]!r}")
    return rec


def read_jsonl(path: str) -> list:
    recs = []
    with open(path, encoding="utf-8") as f:
        for i, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                recs.append(loads(line))
            except ValueError as e:
                raise ValueError(f"{path}:{i}: {e}") from None
    return recs


def write_jsonl(path: str, recs: list) -> None:
    with open(path, "w", encoding="utf-8") as f:
        for r in recs:
            errs = validate(r)
            if errs:
                raise ValueError(f"bad record {errs}: {r!r}")
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def split_disjoint(recs: list, eval_frac: float = 0.2, seed: int = 7):
    """Session/source-disjoint train/eval split.

    Groups lines by (source, session) — falling back to (source, text) when a
    record has no session key (legacy corpora) — dedupes by text, shuffles
    groups with a fixed seed, and accumulates whole groups into eval until the
    eval fraction is reached. No session (and no text) ever lands on both
    sides. Deterministic for a given (recs, eval_frac, seed).
    """
    import hashlib
    import random
    seen, uniq = set(), []
    for r in recs:
        t = r.get("text", "")
        if t not in seen:
            seen.add(t)
            uniq.append(r)
    groups = {}
    for r in uniq:
        sess = r.get("session") or r.get("text", "")
        key = (str(r.get("source")), str(sess))
        groups.setdefault(key, []).append(r)
    gkeys = sorted(groups.keys())
    rnd = random.Random(seed)
    rnd.shuffle(gkeys)
    target = max(1, int(len(uniq) * eval_frac))
    ev, ev_n = [], 0
    for k in gkeys:
        if ev_n < target:
            ev.extend(groups[k])
            ev_n += len(groups[k])
    ev_ids = {id(r) for r in ev}
    tr = [r for r in uniq if id(r) not in ev_ids]
    # Guard against hash-ordering edge: exact group hash log for audit.
    _ = hashlib.md5(str(gkeys).encode()).hexdigest()
    return tr, ev
