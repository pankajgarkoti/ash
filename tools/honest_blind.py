#!/usr/bin/env python3
"""Build and verify the honest blind set used by the oc-router proof.

The raw blind files (data/eval-v2.jsonl, data/eval-v2-probe.jsonl) contain
mechanically labelled lines that no user could type at an ash prompt: SQuAD
trivia fills and documentation prose/tables/prompt markers mined as commands.
This tool publishes the exact inclusion and exclusion rules, writes the kept
set, and verifies that it is disjoint from the training pool by exact text and
by (source, session) group.

    python3 tools/honest_blind.py --out data
"""
import argparse
import collections
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from router_data import ROOT, DATA, blind_set, build_pool, key, verify  # noqa: E402

FUNCTION_WORDS = frozenset(
    "a an the to of and or that with is are was were for from this it you your "
    "not no if then else when while note sure back all up into out on at by as "
    "be been being do does did have has had will would can could should may "
    "might must any some each which who whom whose what where why how".split()
)
SHELL_MARKERS = ("|", "&&", "||", ";", ">", "<", "$", "`", "=", "*", "?",
                 "(", ")", "{", "}", "[", "]", "~", "/", "\n", "\t")
FLAG_RE = re.compile(r"(^|\s)-{1,2}[A-Za-z]")
TABLE_RE = re.compile(r"\t\s*[A-Za-z]")
FRAG_RE = re.compile(r":\s*[|>]")


def strip_quoted(text):
    """Remove quoted spans so prose inside '...' cannot look like shell syntax."""
    out = []
    quote = None
    escaped = False
    for ch in text:
        if escaped:
            escaped = False
            continue
        if ch == "\\":
            escaped = True
            continue
        if quote:
            if ch == quote:
                quote = None
            continue
        if ch in "'\"":
            quote = ch
            continue
        out.append(ch)
    return "".join(out)


def exclusion_reason(rec):
    """Return (rule_id, reason) for an excluded raw-blind line, else None."""
    text = rec["text"]
    label = rec.get("label")
    source = rec.get("source")
    if label not in ("command", "query"):
        return ("bad-label", "label is not command or query")
    if source == "public-squad":
        return ("squad-trivia",
                "SQuAD fill-in-the-blank trivia, not a prompt a user types")
    # Adversarial lines are real queries/commands by owner instruction and are
    # never excluded, including "command that looks like a query" hard cases.
    if label != "command" or source == "adversarial":
        return None
    stripped = text.lstrip()
    if stripped.startswith("$ ") or stripped.startswith("> "):
        return ("doc-prompt-marker", "documentation prompt marker, not typed")
    if TABLE_RE.search(text):
        return ("doc-table-row", "documentation table row, not a typed command")
    if text.strip().startswith(("\"", "'")) and FRAG_RE.search(text):
        return ("doc-fragment", "quoted YAML/doc fragment, not a typed command")
    plain = strip_quoted(text)
    strong = (any(m in plain for m in SHELL_MARKERS)
              or bool(FLAG_RE.search(plain)))
    words = re.findall(r"[A-Za-z']+", plain.lower())
    function_words = sum(1 for w in words if w in FUNCTION_WORDS)
    if not strong and function_words >= 2:
        return ("prose-not-command",
                "documentation prose mined as a command, not a typed command")
    return None


def honest_blind():
    """Return (kept records, excluded records with reasons)."""
    kept, excluded = [], []
    for rec in blind_set():
        why = exclusion_reason(rec)
        if why:
            rec = dict(rec)
            rec["rule"] = why[0]
            rec["reason"] = why[1]
            excluded.append(rec)
        else:
            kept.append(rec)
    return kept, excluded


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(DATA, ""))
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)
    kept, excluded = honest_blind()
    pool, per_file, raw = build_pool()
    evidence = verify(pool, kept)
    raw_texts = {r["text"] for r in raw}
    report = {
        "method": (
            "Honest blind = raw blind minus (E1) public-squad trivia fills, "
            "(E2) doc prompt-marker command lines, (E3) doc table rows, "
            "(E4) quoted YAML/doc fragments, (E5) prose command lines with no "
            "shell syntax and >=2 function words outside quotes. Adversarial "
            "lines are always kept. Training pool is the raw-blind-disjoint "
            "pool from tools/router_data.py."),
        "inclusion": [
            "label is command or query",
            "text is a line a user could type at an ash prompt",
            "no exclusion rule below applies",
            "zero exact-text and zero (source,session) overlap with pool",
        ],
        "exclusions": [
            ["E1", "squad-trivia", "source == public-squad",
             "SQuAD fill-in-the-blank trivia is not an ash prompt"],
            ["E2", "doc-prompt-marker",
             "label command, source != adversarial, starts with '$ ' or '> '",
             "documentation shell prompt marker is not typed"],
            ["E3", "doc-table-row",
             "label command, source != adversarial, tab followed by a letter",
             "documentation table row is not a typed command"],
            ["E4", "doc-fragment",
             "label command, source != adversarial, starts with a quote and contains ': |' or ': >'",
             "YAML/doc fragment is not a typed command"],
            ["E5", "prose-not-command",
             "label command, source != adversarial, after removing quoted spans no shell marker/flag and >=2 function words",
             "documentation prose mined as a command is not a typed command"],
        ],
        "function_words": sorted(FUNCTION_WORDS),
        "shell_markers": list(SHELL_MARKERS),
        "raw_blind_n": len(raw),
        "honest_blind_n": len(kept),
        "removed_total": len(excluded),
        "removed_by_rule": dict(collections.Counter(
            "%s/%s" % (r["rule"], r["label"]) for r in excluded)),
        "removed_by_source": dict(collections.Counter(
            "%s/%s" % (r["source"], r["label"]) for r in excluded)),
        "kept_by_source": dict(collections.Counter(
            "%s/%s" % (r["source"], r["label"]) for r in kept)),
        "removed_lines": [
            {"file": "raw blind", "source": r.get("source"), "session": r.get("session"),
             "label": r["label"], "rule": r["rule"], "text": r["text"]}
            for r in excluded
        ],
        "verification": evidence,
        "raw_blind_texts_present_in_pool": len(raw_texts & {r["text"] for r in pool}),
    }
    with open(os.path.join(args.out, "eval-v2-honest.jsonl"), "w", encoding="utf-8") as f:
        for r in kept:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    with open(os.path.join(args.out, "honest-blind-evidence.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print("raw=%d kept=%d removed=%d" % (len(raw), len(kept), len(excluded)))
    print("removed_by_rule", report["removed_by_rule"])
    print("verification", evidence)
    print("wrote %s, %s" % (os.path.join(args.out, "eval-v2-honest.jsonl"),
                            os.path.join(args.out, "honest-blind-evidence.json")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
