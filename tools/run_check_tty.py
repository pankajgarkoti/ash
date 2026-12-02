#!/usr/bin/env python3
"""Run `make check` under a real pty (no util-linux `script` on this host)."""
import os
import pty
import sys

os.environ.setdefault("TERM", "xterm")
status = pty.spawn(["make", "check"])
sys.exit(os.waitstatus_to_exitcode(status) if status is not None else 0)
