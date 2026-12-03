#!/usr/bin/env python3
"""The honest router: hashed logistic model plus generic shell/NL overrides.

This module is the Python reference for the model compiled into Src/zsh by
tools/export_honest_router.py. Every feature is reproducible in the C loop in
Src/ash_router.c; no Python-only preprocessing is used at decision time.
"""
import json
import math
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

D = 1 << 18
WORD_RE = re.compile(r"[a-z0-9']+")
SHAPES = ("pipe", "and", "semi", "redir", "var", "sub", "flag", "path",
          "assign", "star", "qmark", "quote", "paren", "brace", "nl", "tab",
          "colon", "comma", "dot", "dash", "equals", "tilde", "capfirst")
FLAG_RE = re.compile(r"(^|\s)-{1,2}[a-z0-9]")
ASSIGN_RE = re.compile(r"^[a-z_][a-z0-9_]*=")
NL_OPEN = re.compile(
    r"^(please|can you|could you|would you|how|what|why|when|where|who|"
    r"are you|is it|do you|does|did|tell me|help me|i need|i want|"
    r"we need|let me|may i)\b")
LABEL_COLON = re.compile(r"^[A-Za-z][A-Za-z ]{0,24}:")
FUNCTION_WORDS = frozenset(
    "a an the to of and or that with is are was were for from this it you your "
    "not no if then else when while note sure back all up into out on at by as "
    "be been being do does did have has had will would can could should may "
    "might must any some each which who whom whose what where why how".split())
KNOWN_COMMANDS = frozenset(
    "echo git ls cd cp mv rm mkdir cat head tail grep find awk sed jq curl "
    "wget ssh sudo make cmake go python python3 pip cargo docker kubectl "
    "brew npm node test pwd who whoami env export source printf true false".split())
REQUEST_VERBS = frozenset(
    "commit clean delete remove rename undo force block track diagnose "
    "explain summarize compare search list find reboot uninstall remind "
    "report merge build fix update check".split())
MODEL_PATH = os.path.join(ROOT, "models", "oc-honest-router.json")
_CACHE = {}


def hash_feature(f):
    """FNV-1a with a sign bit, identical in Python and C."""
    v = _CACHE.get(f)
    if v is None:
        h = 0x811c9dc5
        for ch in f.encode("utf-8"):
            h ^= ch
            h = (h * 0x01000193) & 0xffffffff
        v = (h % D, 1.0 if ((h >> 16) & 1) else -1.0)
        _CACHE[f] = v
    return v


def strong_shell(t):
    """Shell shape from LABELING.md rule 1, extended to numeric flags."""
    return ("|" in t or "&&" in t or "||" in t or ";" in t or ">" in t
            or "<" in t or "$(" in t or "$" in t or "`" in t or "{{" in t
            or bool(FLAG_RE.search(t)) or bool(ASSIGN_RE.match(t)))


def features(text):
    t = text.lower()
    words = WORD_RE.findall(t[:800])[:150]
    norm = re.sub(r"\s+", " ", t)[:400]
    out = ["w:" + w for w in words]
    out += ["b:" + a + "+" + b for a, b in zip(words, words[1:])]
    out += ["g:" + a + "+" + b + "+" + c
            for a, b, c in zip(words, words[1:], words[2:])]
    for n in (3, 4, 5):
        out += ["c%d:" % n + norm[i:i + n] for i in range(len(norm) - n + 1)]
    if words:
        out.append("first:" + words[0])
        out.append("first2:" + words[0] + "+" + (words[1] if len(words) > 1 else ""))
        for i, w in enumerate(words[:3]):
            out.append("pos%d:%s" % (i, w))
    has = {
        "pipe": "|" in t, "and": "&&" in t, "semi": ";" in t,
        "redir": ">" in t or "<" in t, "var": "$" in t,
        "sub": "`" in t or "$(" in t, "flag": bool(FLAG_RE.search(t)),
        "path": "/" in t, "assign": bool(ASSIGN_RE.match(t)),
        "star": "*" in t, "qmark": "?" in t, "quote": "'" in t or '"' in t,
        "paren": "(" in t or ")" in t, "brace": any(c in t for c in "{}[]"),
        "nl": "\n" in t, "tab": "\t" in t, "colon": ":" in t,
        "comma": "," in t, "dot": "." in t, "dash": "-" in t,
        "equals": "=" in t, "tilde": "~" in t,
        "capfirst": bool(t[:1].isalpha() and t[0].isupper()),
    }
    out += ["@%d" % i for i, k in enumerate(SHAPES) if has[k]]
    out += ["@64", "@%d" % (65 + min(len(t) // 10, 120)),
            "@%d" % (190 + min(len(words), 20))]
    out += ["@300-q" if "?" in t else "@300-nq",
            "@301-endq" if t.rstrip().endswith("?") else "@301-noendq"]
    if NL_OPEN.match(t.strip()):
        out.append("@306-nl-open")
    if strong_shell(t):
        out.append("@308-shell")
    idx, vals, seen = [], [], set()
    for f in out:
        i, v = hash_feature(f)
        if i in seen:
            continue
        seen.add(i)
        idx.append(i)
        vals.append(v)
    return idx, vals


def rule_decision(text):
    """1 query, 0 command, None when the model must decide."""
    t = text.strip().lower()
    words = WORD_RE.findall(t)
    if t.startswith("?"):
        return 1
    if t.startswith("!"):
        return 0
    if strong_shell(t) or (words and words[0] == "echo"):
        return 0
    if NL_OPEN.match(t):
        return 1
    if LABEL_COLON.match(t) and "/" not in t and "=" not in t:
        return 1
    known_first = bool(words) and words[0] in KNOWN_COMMANDS
    if words and words[0] in REQUEST_VERBS:
        return 1
    if t.endswith("please") and not known_first:
        return 1
    function_words = sum(1 for w in words if w in FUNCTION_WORDS)
    if (function_words >= 2 and "/" not in t and "=" not in t
            and not known_first):
        return 1
    return None


def round3(x):
    # C ash_round3: printf("%.3f") then trim trailing zeros.
    return float("%.3f" % x)


class HonestRouter:
    def __init__(self, path=MODEL_PATH):
        blob = json.load(open(path, encoding="utf-8"))
        self.weights = blob["weights"]
        self.intercept = blob["intercept"]
        self.threshold = blob["threshold"]
        assert len(self.weights) == D

    def score(self, text):
        idx, vals = features(text)
        return self.intercept + sum(w * v for w, v in zip(
            (self.weights[i] for i in idx), vals))

    def route(self, text):
        forced = rule_decision(text)
        if forced is not None:
            label = "query" if forced else "command"
            conf = 1.0
            via = "honest-rule"
        else:
            score = self.score(text)
            p = 1.0 / (1.0 + math.exp(-max(-40.0, min(40.0, score))))
            query = score >= self.threshold
            label = "query" if query else "command"
            conf = round3(p if query else 1.0 - p)
            via = "honest-model"
        return {"label": label, "confidence": conf, "via": via,
                "hybrid": label, "cnn": "command"}
