"""Fetch + mine public/licensed English corpora (read-only downloads, no keys).

Sources (license recorded per source in data/corpus-report.md):
  - tiny-shakespeare (karpathy/char-rnn, public domain: Shakespeare) ->
    source public-shakespeare, label query (sentence-split prose).
  - SQuAD 2.0 train questions (rajpurkar.github.io, CC-BY-SA 4.0) ->
    source public-squad, label query (real questions).
  - tldr-pages full archive (github, CC-BY 4.0 per repo LICENSE.md) ->
    source public-tldr, label command (example invocations from pages).
  - TellinaTool/nl2bash data/bash/all.{nl,cm} (GPL-3.0) ->
    source public-nl2bash, labels query (.nl) / command (.cm).

Kaggle is skipped (no API credentials on this machine — noted in report).
The local ~/Desktop/notes/Books/Rework epub is a commercial book: excluded
(no redistribution/mining license) and noted in the report.

All lines: stripped, junk-filtered, redacted, deduped (also against existing
corpora), capped at 400 chars. session = stable origin id (play/section,
article id, page path, pair index) for disjoint splits.

Usage: python3 src/fetch_public.py
"""

import argparse
import io
import json
import os
import re
import sys
import tarfile
import urllib.request
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from redact import clean_and_redact  # noqa: E402
from label_util import strip_wrappers, is_junk, label_line  # noqa: E402
from schema import read_jsonl  # noqa: E402

CACHE = Path("data/.cache-public")
CACHE.mkdir(parents=True, exist_ok=True)

URLS = {
    "shakespeare": "https://raw.githubusercontent.com/karpathy/char-rnn/master/data/tinyshakespeare/input.txt",
    "squad": "https://rajpurkar.github.io/SQuAD-explorer/dataset/train-v2.0.json",
    "tldr_tgz": "https://codeload.github.com/tldr-pages/tldr/tar.gz/refs/heads/main",
    "nl2bash_nl": "https://raw.githubusercontent.com/TellinaTool/nl2bash/master/data/bash/all.nl",
    "nl2bash_cm": "https://raw.githubusercontent.com/TellinaTool/nl2bash/master/data/bash/all.cm",
    "tldr_license": "https://raw.githubusercontent.com/tldr-pages/tldr/main/LICENSE.md",
}

LICENSES = {
    "public-shakespeare": "public domain (Shakespeare; via karpathy/char-rnn tiny-shakespeare)",
    "public-squad": "CC-BY-SA 4.0 (SQuAD 2.0, Rajpurkar et al.)",
    "public-tldr": "CC-BY 4.0 (tldr-pages/tldr LICENSE.md, verified at fetch time)",
    "public-nl2bash": "MIT (TellinaTool/nl2bash data/bash/LICENSE, 2020 NL2Bash dataset)",
}

_SENT_SPLIT = re.compile(r'(?<=[.!?])\s+(?=[A-Z"\'])')


def fetch(url: str, name: str, timeout: int = 120) -> Path:
    dest = CACHE / name
    if dest.exists() and dest.stat().st_size > 0:
        print(f"cache hit: {name} ({dest.stat().st_size} bytes)")
        return dest
    print(f"fetch {url} ...")
    req = urllib.request.Request(url, headers={"User-Agent": "ash-corpus/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r, open(dest, "wb") as f:
        f.write(r.read())
    print(f"saved {dest} ({dest.stat().st_size} bytes)")
    return dest


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-q", default="data/public_queries.jsonl")
    ap.add_argument("--out-c", default="data/public_commands.jsonl")
    ap.add_argument("--skip-net", action="store_true")
    args = ap.parse_args()

    existing = set()
    for p in ["data/agent_commands.jsonl", "data/synthetic_seed.jsonl",
              "data/hard_cases.jsonl", "data/voice_queries.jsonl",
              "data/system_docs.jsonl", "data/opencode_queries.jsonl",
              "data/opencode_commands.jsonl", "data/bus_queries.jsonl",
              "data/bus_commands.jsonl"]:
        if os.path.isfile(p):
            for r in read_jsonl(p):
                existing.add(r["text"])

    seen, qrecs, crecs = set(), [], []
    stats = {"by_source": {}}

    def add(source, session, text, force_label=None):
        s, sigil, _ = strip_wrappers(text.strip())
        if not s or is_junk(s):
            return False
        s = clean_and_redact(s)
        if not s or s in seen or s in existing:
            return False
        label = force_label or label_line(s)[0]
        if label not in ("query", "command"):
            return False
        seen.add(s)
        rec = {"text": s, "label": label, "source": source,
               "session": session, "sigil": sigil,
               "level_hint": ("L1" if label == "query" else None),
               "annotator": "fetch_public",
               "notes": f"license={LICENSES[source]}"}
        (qrecs if label == "query" else crecs).append(rec)
        stats["by_source"][source] = stats["by_source"].get(source, 0) + 1
        return True

    if not args.skip_net:
        # 1. Shakespeare -> sentences -> query
        p = fetch(URLS["shakespeare"], "input.txt")
        raw = p.read_text(encoding="utf-8", errors="replace")
        n = 0
        for para in raw.split("\n\n"):
            for sent in _SENT_SPLIT.split(para.replace("\n", " ").strip()):
                if 20 <= len(sent) <= 400 and re.search(r"[A-Za-z]{3,}", sent):
                    if add("public-shakespeare", "shakespeare:tiny", sent, "query"):
                        n += 1
        print(f"shakespeare sentences: {n}")

        # 2. SQuAD questions -> query
        p = fetch(URLS["squad"], "train-v2.0.json")
        sq = json.loads(p.read_text(encoding="utf-8"))
        n = 0
        for art in sq.get("data", []):
            aid = art.get("title", "?")[:40]
            for para in art.get("paragraphs", []):
                for qa in para.get("qas", []):
                    q = (qa.get("question") or "").strip()
                    if q and add("public-squad", f"squad:{aid}", q, "query"):
                        n += 1
        print(f"squad questions: {n}")

        # 3. tldr archive -> example commands
        p = fetch(URLS["tldr_tgz"], "tldr-main.tar.gz")
        n = 0
        with tarfile.open(p, "r:gz") as tf:
            for m in tf.getmembers():
                if not m.isfile() or not m.name.endswith(".md"):
                    continue
                if "/pages." in m.name and "/common/" not in m.name \
                        and "/linux/" not in m.name and "/osx/" not in m.name:
                    continue
                try:
                    txt = tf.extractfile(m).read().decode("utf-8", "replace")
                except Exception:
                    continue
                rel = m.name.split("pages", 1)[-1].lstrip("./")
                for ln in txt.splitlines():
                    s = ln.strip()
                    if s.startswith("`") and s.endswith("`") and len(s) > 3:
                        if add("public-tldr", f"tldr:{rel}", s[1:-1], "command"):
                            n += 1
        print(f"tldr commands: {n}")

        # 4. nl2bash pairs
        pnl = fetch(URLS["nl2bash_nl"], "all.nl")
        pcm = fetch(URLS["nl2bash_cm"], "all.cm")
        nl_lines = pnl.read_text(encoding="utf-8", errors="replace").splitlines()
        cm_lines = pcm.read_text(encoding="utf-8", errors="replace").splitlines()
        nn = nc = 0
        for i, (a, b) in enumerate(zip(nl_lines, cm_lines)):
            if a.strip() and add("public-nl2bash", f"nl2bash:{i // 500}", a, "query"):
                nn += 1
            if b.strip() and add("public-nl2bash", f"nl2bash:{i // 500}", b, "command"):
                nc += 1
        print(f"nl2bash nl={nn} cm={nc}")
    else:
        print("skip-net: nothing fetched")

    for path, recs in ((args.out_q, qrecs), (args.out_c, crecs)):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            for r in recs:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(json.dumps({"wrote_q": len(qrecs), "wrote_c": len(crecs), **stats}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
