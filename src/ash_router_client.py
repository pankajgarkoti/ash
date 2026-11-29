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


def connect(tries=40, delay=0.1, timeout=1.0):
    last = None
    for _ in range(tries):
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(timeout)
        try:
            s.connect(str(SOCK))
            return s
        except OSError as exc:
            last = exc
            s.close()
            if delay:
                time.sleep(delay)
    raise SystemExit(f"ash-router socket unavailable: {last}")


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
    argv = sys.argv[1:]
    warm_mode = "--warm" in argv
    no_start = "--no-start" in argv
    argv = [a for a in argv if a not in ("--warm", "--no-start")]
    if warm_mode:
        # Runs in the background at source time: wait until the daemon can
        # actually answer (the socket is bound before its models are loaded).
        ensure_daemon()
        s = connect()
        try:
            s.settimeout(30.0)
            s.sendall((json.dumps({"text": "ping"}) + "\n").encode())
            s.makefile("r").readline()
        except (OSError, TimeoutError):
            pass
        finally:
            s.close()
        return
    text = argv[0] if argv else sys.stdin.read().strip()
    if not text:
        raise SystemExit("empty text")
    if no_start:
        # Preexec path: fail fast, never start a daemon or wait for the prompt.
        try:
            s = connect(tries=1, delay=0, timeout=0.5)
        except SystemExit:
            return
        timeout = 0.5
    else:
        ensure_daemon()
        s = connect()
        timeout = 30.0  # a cold daemon may still be loading its models
    try:
        s.settimeout(timeout)
        s.sendall((json.dumps({"text": text}) + "\n").encode())
        reply = s.makefile("r").readline()
    except (OSError, TimeoutError):
        return
    finally:
        s.close()
    print(reply.strip())


if __name__ == "__main__":
    main()
