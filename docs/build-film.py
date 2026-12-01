#!/usr/bin/env python3
"""Promote the chosen final cut to launch-film.html.

The films are hand-authored, self-contained HTML documents. The source of truth
is launch-film-v4.html (see docs/film-iterations.md). The original version of
this script generated the first draft and would overwrite the chosen film with
that draft, so it is now a simple copy.
"""
import pathlib
import shutil

HERE = pathlib.Path(__file__).resolve().parent
SRC = HERE / "launch-film-v4.html"
OUT = HERE / "launch-film.html"


def main():
    shutil.copyfile(SRC, OUT)
    print(f"promoted {SRC.name} -> {OUT.name} ({OUT.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
