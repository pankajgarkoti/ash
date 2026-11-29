#!/usr/bin/env python3
"""Tiny stdlib client for the local ash router daemon. Auto-starts it if needed."""
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOCK = Path(os.environ.get(
    "ASH_ROUTER_SOCKET",
    str(Path(os.environ.get("XDG_RUNTIME_DIR", "/tmp")) / f"ash-router-{os.getuid()}.sock")))


def connect():
    for _ in range(40):
        try:
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            s.connect(str(SOCK))
            return s
        except OSError:
            s.close() if 's' in dir() else None
            time.sleep(0.1)
    raise SystemExit("ash-router socket unavailable")


def ensure_daemon():
    try:
        probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        probe.connect(str(SOCK))
        probe.close()
        return
    except OSError:
        pass
    log = open("/tmp/opencode/ash-router.log", "ab", buffering=0)
    subprocess.Popen(
        [sys.executable, str(ROOT / "src" / "ash_router.py"), "--serve"],
        stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
    log.close()
    time.sleep(0.5)


def main():
    text = sys.argv[1] if len(sys.argv) > 1 else sys.stdin.read().strip()
    if not text:
        raise SystemExit("empty text")
    ensure_daemon()
    s = connect()
    try:
        s.sendall((json.dumps({"text": text}) + "\n").encode())
        reply = s.makefile("r").readline()
    finally:
        s.close()
    print(reply.strip())


if __name__ == "__main__":
    main()
