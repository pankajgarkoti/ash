#!/usr/bin/env python3
"""Print the blind-set construction evidence as JSON.

    python3 tools/blind_split.py [--out /tmp/opencode/blind-evidence.json]
"""
import argparse
import json

from router_data import build_pool, blind_set, verify


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out")
    a = ap.parse_args()
    pool, stats, blind = build_pool()
    evidence = verify(pool, blind)
    report = {"method": "blind = eval-v2.jsonl + eval-v2-probe.jsonl; "
                        "pool = all labelled corpora minus blind exact texts, "
                        "blind (source, session) groups and gold-vetoed texts",
              "evidence": evidence, "per_file": stats,
              "blind_composition": {}}
    for r in blind:
        k = (r.get("source"), r.get("label"))
        report["blind_composition"]["%s/%s" % k] = report["blind_composition"].get("%s/%s" % k, 0) + 1
    text = json.dumps(report, indent=2)
    print(text)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            f.write(text + "\n")


if __name__ == "__main__":
    main()
