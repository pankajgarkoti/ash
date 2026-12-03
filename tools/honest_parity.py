#!/usr/bin/env python3
"""Parity of the shipped ash-route builtin against tools/honest_router.py.

    python3 tools/honest_parity.py

Feeds NUL-delimited lines to one built zsh process, then compares every label
and confidence with the Python reference for the compiled model.
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from honest_blind import honest_blind  # noqa: E402
from honest_router import HonestRouter  # noqa: E402
from route_eval import run  # noqa: E402

SMOKE = ["hi", "ls", "git status", "commit this", "!ls",
         "what's in this dir", "?what's in this dir",
         "clean this up", "please clean up merged branches"]


def main():
    blind, _ = honest_blind()
    # The shipped ash-route builtin caps one argv at ASH_MAX_QUERY=2000 bytes;
    # overlong lines become an empty argv. Compare only lines inside that cap.
    capped = [r["text"] for r in blind
              if len(r["text"].encode("utf-8")) + 2 < 2000]
    skipped = len(blind) - len(capped)
    texts = SMOKE + capped
    env = os.environ.copy()
    env["ASH_TRANSCRIPT_DIR"] = os.environ.get("TMPDIR", "/tmp") + "/honest-parity-transcripts"
    decisions = run(os.path.join(ROOT, "Src", "zsh"), texts, env)
    router = HonestRouter()
    label_ok = conf_ok = both = 0
    diffs = []
    for text, d in zip(texts, decisions):
        p = router.route(text)
        lo = p["label"] == d["label"]
        dc = abs(float(p["confidence"]) - float(d["confidence"]))
        co = dc <= 0.0011
        label_ok += lo
        conf_ok += co
        both += lo and co
        if not (lo and co):
            diffs.append((text, p, d))
    n = len(texts)
    print("HONEST_PARITY n=%d skipped_over_2000_bytes=%d label=%d/%d "
          "conf=%d/%d full=%d/%d" %
          (n, skipped, label_ok, n, conf_ok, n, both, n))
    for text, p, d in diffs[:10]:
        print("  %r py=%s/%s c=%s/%s" %
              (text[:120], p["label"], p["confidence"],
               d["label"], d["confidence"]))
    return 0 if both == n else 1


if __name__ == "__main__":
    raise SystemExit(main())
