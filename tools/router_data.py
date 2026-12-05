"""Shared data helpers for the oc-router blind proof.

The blind set is the existing held-out eval and command probe:
data/eval-v2.jsonl plus data/eval-v2-probe.jsonl. The training pool is built
from the remaining labelled corpora after removing every blind text and every
blind (source, session) group, plus every gold-vetoed text. This module makes
that split reproducible and verifies disjointness programmatically.
"""
import csv
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")

BLIND_FILES = ("eval-v2.jsonl", "eval-v2-probe.jsonl")
# Directly authored conversational rows. Only split A is training data; split
# B is a held-out evaluation file and is deliberately absent from this list.
CSV_POOL_FILES = ("synthetic-conv-A.csv",)
POOL_FILES = (
    "eval-v2-train.jsonl", "public_queries.jsonl", "opencode-user-prompts.jsonl",
    "agent_commands.jsonl", "public_commands.jsonl", "system_docs.jsonl",
    "bus_commands.jsonl", "bus_queries.jsonl", "voice_queries.jsonl",
    "hard_cases.jsonl", "synthetic_seed.jsonl", "real-query-labels.jsonl",
    "gold_labels.jsonl", "gold-f-labels.jsonl", "gold-a-labels.jsonl",
    "gold-b-labels.jsonl", "gold-c-labels.jsonl",
)
VETO_FILES = (
    "gold_labels.jsonl", "gold-a-labels.jsonl", "gold-b-labels.jsonl",
    "gold-c-labels.jsonl", "gold-d-labels.jsonl", "gold-e-labels.jsonl",
    "gold-f-labels.jsonl", "gold-labels-ruled.jsonl", "hard_cases.jsonl",
    "voice_queries.jsonl", "bus_queries.jsonl", "opencode_queries.jsonl",
    "opencode-user-prompts.jsonl",
)


def key(r):
    return (str(r.get("source")), str(r.get("session") or r["text"]))


def load(name):
    with open(os.path.join(DATA, name), encoding="utf-8") as f:
        return [json.loads(line) for line in f]


def blind_set():
    recs = []
    for name in BLIND_FILES:
        for r in load(name):
            if r.get("label") in ("command", "query"):
                recs.append(r)
    return recs


def load_csv(name):
    """Load an authored CSV and derive source/session group metadata.

    The CSV columns are text,label,category,split. Source is derived from the
    split and session from the row ordinal, so A and B can never share a group.
    """
    out = []
    with open(os.path.join(DATA, name), newline="", encoding="utf-8") as f:
        for i, row in enumerate(csv.DictReader(f), 1):
            out.append({
                "text": row["text"],
                "label": row["label"],
                "category": row["category"],
                "source": "synthetic-" + row["split"],
                "session": "row-%05d" % i,
                "split": row["split"],
            })
    return out


def veto_set():
    out = set()
    for name in VETO_FILES:
        if not os.path.isfile(os.path.join(DATA, name)):
            continue
        for r in load(name):
            if r.get("label") in ("mixed", "excluded", "out_of_scope"):
                out.add(r["text"])
    return out


def build_pool():
    """Return (records, per-file stats). Pool is blind-disjoint by construction."""
    blind = blind_set()
    blind_texts = {r["text"] for r in blind}
    blind_groups = {key(r) for r in blind}
    veto = veto_set()
    labels, stats = {}, {}
    # Authored conversational rows (split A only) are deliberately exempt from
    # the mined-corpus veto: their labels come from the author, not from shape.
    for name in CSV_POOL_FILES:
        path = os.path.join(DATA, name)
        if not os.path.isfile(path):
            continue
        n = dropped_text = dropped_group = dropped_label = kept = conflicts = 0
        for r in load_csv(name):
            n += 1
            lab = r.get("label")
            if lab not in ("command", "query"):
                dropped_label += 1
                continue
            if r["text"] in blind_texts:
                dropped_text += 1
                continue
            if key(r) in blind_groups:
                dropped_group += 1
                continue
            if r["text"] in labels and labels[r["text"]] != lab:
                conflicts += 1
                continue
            labels[r["text"]] = lab
            kept += 1
        stats[name] = dict(raw=n, kept=kept, dropped_label=dropped_label,
                           dropped_veto=0, dropped_blind_text=dropped_text,
                           dropped_blind_group=dropped_group, conflicting=conflicts,
                           authored=True)
    for name in POOL_FILES:
        path = os.path.join(DATA, name)
        if not os.path.isfile(path):
            continue
        n = dropped_text = dropped_group = dropped_veto = dropped_label = kept = conflicts = 0
        for r in load(name):
            n += 1
            lab = r.get("label")
            if lab not in ("command", "query"):
                dropped_label += 1
                continue
            if r["text"] in veto:
                dropped_veto += 1
                continue
            if r["text"] in blind_texts:
                dropped_text += 1
                continue
            if key(r) in blind_groups:
                dropped_group += 1
                continue
            if r["text"] in labels and labels[r["text"]] != lab:
                conflicts += 1
                continue
            labels[r["text"]] = lab
            kept += 1
        stats[name] = dict(raw=n, kept=kept, dropped_label=dropped_label,
                           dropped_veto=dropped_veto, dropped_blind_text=dropped_text,
                           dropped_blind_group=dropped_group, conflicting=conflicts)
    recs = [{"text": t, "label": l} for t, l in labels.items()]
    return recs, stats, blind


def verify(pool, blind):
    pt = {r["text"] for r in pool}
    pg = {key(r) for r in pool}
    bt = {r["text"] for r in blind}
    bg = {key(r) for r in blind}
    return dict(pool_n=len(pool), blind_n=len(blind),
                exact_text_overlap=len(pt & bt),
                source_session_group_overlap=len(pg & bg),
                blind_unique_texts=len(bt), blind_unique_groups=len(bg))
