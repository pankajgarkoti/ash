"""Mine command-class router lines from system docs (offline, read-only).

Sources (all already on this machine, no network):
  1. man page EXAMPLES sections (`man <cmd> | col -b`): literal invocations.
  2. Light SYNOPSIS templating: first-alternative expansion with realistic
     placeholder substitution (only emitted when fully concrete).
  3. Example shell scripts under /usr/share/doc (`*.sh`): real lines.
  4. README prompt lines (`$ cmd ...`) under /usr/share/doc.

Every line is labeled `command`, source `system-docs`, session = origin id
(e.g. `man:tar`, `doc:git/contrib/...`). Consumers split train/eval by
session hash so no origin file leaks across the split. Lines are redacted
(`redact.clean_and_redact`), deduped within the mined set and against the
existing corpora.

Usage:
  python3 src/mine_system_docs.py --out data/system_docs.jsonl
"""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from baseline import KNOWN_CMDS  # noqa: E402
from redact import clean_and_redact  # noqa: E402
from schema import read_jsonl, write_jsonl  # noqa: E402

KNOWN = set(KNOWN_CMDS)
SECTION = re.compile(r"^[A-Z][A-Z0-9 /,\-]{2,40}$")
PROMPT = re.compile(r"^\s*[$#%>]\s+(\S.*)$")
PLACEHOLDERS = {
    "file": "file.txt", "filename": "notes.txt", "path": "./data",
    "dir": "./data", "directory": "./build", "host": "example.com",
    "hostname": "pi.local", "user": "pankaj", "name": "backup",
    "archive": "backup.tar.gz", "url": "https://example.com/x",
    "interface": "eth0", "service": "sshd", "unit": "sshd.service",
    "package": "htop", "branch": "main", "remote": "origin",
    "image": "fedora:41", "container": "web", "port": "8080",
    "pid": "1234", "topic": "notes", "key": "id_ed25519",
    "pattern": "error", "query": "invoice", "args": "--help",
    "command": "status", "options": "-la", "option": "-r",
    "expression": "1+1", "n": "5", "count": "3", "size": "100M",
    "device": "/dev/sda1", "mountpoint": "/mnt/usb",
    "destination": "./out", "source": "./src",
}
BARE_OK = re.compile(r"^[a-z][a-z0-9.+-]{1,30}$")


def _first_token(line):
    toks = line.split()
    i = 0
    while i < len(toks) and toks[i] in ("sudo", "env", "nohup", "time"):
        i += 1
    return toks[i].lower().rstrip(",:;") if i < len(toks) else ""


def looks_like_command(line):
    """Real invocation shape: known cmd first, or shell-shape syntax."""
    s = line.strip()
    if not (1 < len(s) <= 200) or "\n" in s:
        return False
    if PROMPT.match(s):
        return True
    first = _first_token(s)
    if first in KNOWN:
        return True
    # Shell-shape: only when there is a real command position (≥2 tokens)
    # and the line is not a script fragment (leading - { } ( ! [).
    if len(s.split()) >= 2 and re.search(
            r"[|<>]|\$\(|&&|\|\||(^|\s)-[A-Za-z]|\.(sh|py|service|conf|jsonl?|md|txt|tar(\.gz)?)\b", s):
        if first[:1] in "-{}(]![" or first.startswith("#"):
            return False
        if first in ("if", "then", "else", "fi", "for", "do", "done",
                     "function", "return", "echox", "or", "and"):
            return False
        return True
    return False


def is_complete(line):
    """Drop fragments: continuations, trailing operators, expression pieces."""
    s = line.strip()
    if re.search(r"[\\|&><(,;]\s*$", s):
        return False
    first = s.split()[0] if s.split() else ""
    if not first or first[:1] in "-{}(]![" or first.startswith("#"):
        return False
    if first in ("if", "then", "else", "elif", "fi", "for", "while",
                 "until", "do", "done", "case", "esac", "function",
                 "return", "select", "time", "coproc", "or", "and"):
        return False
    if len(s.split()) == 1 and first not in KNOWN:
        return False
    return True


def substitute_placeholders(s):
    def repl(m):
        key = m.group(1).lower().split()[0].strip("[]()")
        key = re.sub(r"[^a-z]", "", key)
        for k, v in PLACEHOLDERS.items():
            if k in key or key in k:
                return v
        return "x"
    return re.sub(r"<([^<>]{1,30})>", repl, s)


def man_examples(cmd):
    """Literal invocation lines from the man EXAMPLES section."""
    try:
        p1 = subprocess.run(["man", cmd], capture_output=True, timeout=30)
        p2 = subprocess.run(["col", "-b"], input=p1.stdout,
                            capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return []
    lines = p2.stdout.decode("utf-8", "replace").splitlines()
    out, in_ex, seen_hdr = [], False, False
    for ln in lines:
        if SECTION.match(ln.strip()) and len(ln.strip().split()) <= 3:
            in_ex = ln.strip().startswith("EXAMPLE")
            seen_hdr = seen_hdr or in_ex
            continue
        if not in_ex:
            continue
        if not ln.strip():
            continue
        m = PROMPT.match(ln)
        cand = m.group(1) if m else ln.strip()
        if looks_like_command(cand):
            out.append(cand)
    return out


def man_synopsis(cmd):
    """First-alternative SYNOPSIS expansion; only fully-concrete lines."""
    try:
        p1 = subprocess.run(["man", cmd], capture_output=True, timeout=30)
        p2 = subprocess.run(["col", "-b"], input=p1.stdout,
                            capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return []
    lines = p2.stdout.decode("utf-8", "replace").splitlines()
    syn, in_syn = [], False
    for ln in lines:
        if SECTION.match(ln.strip()) and len(ln.strip().split()) <= 3:
            if in_syn:
                break
            in_syn = ln.strip().startswith("SYNOPSIS")
            continue
        if in_syn and ln.strip():
            syn.append(ln.strip())
    if not syn:
        return []
    s = " ".join(syn)
    s = re.sub(r"\s+", " ", s)
    s = s.split("[")[0].strip()  # mandatory prefix only
    s = re.sub(r"\{[^}]*\}", "", s)
    parts = [p.strip() for p in s.split("|")]
    s = parts[0]
    s = re.sub(r"\s*\.\.\.\s*", " ", s)
    s = substitute_placeholders(s)
    if re.search(r"[<>\[\]{}]", s):
        return []
    cands = [s, cmd]  # mandatory prefix + bare command; no flag
    # synthesis (a bare `cmd -f` with a flag that needs an argument is a
    # fragment, not an invocation users type, so it is never emitted).
    return [c for c in cands if looks_like_command(c) and is_complete(c)]


def doc_files():
    for root, _, files in os.walk("/usr/share/doc"):
        for f in files:
            p = os.path.join(root, f)
            if f.endswith(".sh"):
                yield p, "sh"
            elif f.upper().startswith("README"):
                yield p, "readme"


def script_lines(path):
    out = []
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for ln in fh:
                s = ln.strip()
                if not s or s.startswith("#") or s.startswith(("if ", "then", "else", "fi", "for ", "do", "done", "function ", "return ", "{", "}", "case ", "esac")):
                    continue
                if looks_like_command(s):
                    out.append(s)
    except OSError:
        return []
    return out


def readme_lines(path):
    out = []
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            in_fence = False
            for ln in fh:
                if ln.strip().startswith("```"):
                    in_fence = not in_fence
                    continue
                m = PROMPT.match(ln.rstrip("\n"))
                if m and looks_like_command(m.group(1)):
                    out.append(m.group(1))
                elif in_fence and looks_like_command(ln.strip()):
                    out.append(ln.strip())
    except OSError:
        return []
    return out


def split_by_origin(recs, eval_frac=0.2):
    """Origin-disjoint split: all lines from one session (one man page /
    one doc file) land on a single side, via md5(session) % 10."""
    tr, ev = [], []
    for r in recs:
        h = int(hashlib.md5(str(r.get("session")).encode()).hexdigest(), 16)
        (ev if (h % 10) < round(eval_frac * 10) else tr).append(r)
    return tr, ev


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="data/system_docs.jsonl")
    ap.add_argument("--max-commands", type=int, default=400)
    ap.add_argument("--max-lines", type=int, default=6000)
    ap.add_argument("--existing", action="append",
                    default=["data/agent_commands.jsonl",
                             "data/synthetic_seed.jsonl",
                             "data/hard_cases.jsonl"])
    args = ap.parse_args()

    have_man = set()
    for c in sorted(KNOWN):
        try:
            p = subprocess.run(["man", "-w", c], capture_output=True,
                               timeout=15)
            if p.returncode == 0 and p.stdout.strip():
                have_man.add(c)
        except (OSError, subprocess.SubprocessError):
            pass
        if len(have_man) >= args.max_commands:
            break
    print(f"commands with man pages: {len(have_man)}", file=sys.stderr)

    seen, recs, stats = set(), [], {"man_examples": 0, "man_synopsis": 0,
                                    "sh": 0, "readme": 0, "dropped_overlap": 0}

    def add(text, session, kind):
        text = substitute_placeholders(text)  # <file> -> file.txt, etc.
        if re.search(r"<[^<>]{1,30}>", text):
            return  # unmappable placeholder left; not a real invocation
        if not looks_like_command(text) or not is_complete(text):
            return
        if "…" in text or "..." in text:
            return
        if re.search(r"</?(br|hr|p|div|span|a|code|pre|em|strong|li|[ou]l|table|[td]r|th|h[1-6])[\s>/]", text):
            return  # HTML formatting artifact, not an invocation
        t = clean_and_redact(text)
        if t.split()[0].startswith("[REDACTED"):
            return  # redaction ate the command position; shape unusable
        if not t or len(t) > 200 or t in seen:
            return
        seen.add(t)
        recs.append({"text": t, "label": "command", "source": "system-docs",
                     "sigil": None, "level_hint": None, "annotator": "mine",
                     "notes": "", "session": session})
        stats[kind] += 1

    for c in sorted(have_man):
        for ln in man_examples(c):
            add(ln, f"man:{c}", "man_examples")
        for ln in man_synopsis(c):
            add(ln, f"man:{c}", "man_synopsis")

    for path, kind in doc_files():
        lines = script_lines(path) if kind == "sh" else readme_lines(path)
        rel = os.path.relpath(path, "/usr/share/doc")
        for ln in lines:
            add(ln, f"doc:{rel}", kind)
        if len(recs) >= args.max_lines * 2:
            break

    existing = set()
    for p in args.existing:
        if os.path.isfile(p):
            for r in read_jsonl(p):
                existing.add(r["text"])
    kept = [r for r in recs if r["text"] not in existing]
    stats["dropped_overlap"] = len(recs) - len(kept)
    kept = kept[:args.max_lines]

    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    write_jsonl(args.out, kept)
    by_sess = {}
    for r in kept:
        by_sess[r["session"]] = by_sess.get(r["session"], 0) + 1
    print(json.dumps({"wrote": len(kept), "origins": len(by_sess),
                      **stats}, indent=2))
    top = sorted(by_sess.items(), key=lambda kv: -kv[1])[:8]
    print("top origins:", top)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
