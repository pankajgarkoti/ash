"""JSONL data schema for router training data.

Record: {"text","label","source","sigil","level_hint","annotator","notes"}
  label: command | query | mixed | out_of_scope | null (null = unlabeled)
  source: synthetic | history | agent-opencode | agent-claude | voice | adversarial
  sigil: null | "?" | "!"

Owner decision (28 Nov): the router is ENGLISH-ONLY. Non-English lines are
`out_of_scope`: they stay in the corpus for audit but never train the model and
never count as false negatives in eval.
"""
import json

LABELS = ("command", "query", "mixed", "out_of_scope", None)
SOURCES = ("synthetic", "history", "agent-opencode", "agent-claude",
           "voice", "adversarial", "system-docs")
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
