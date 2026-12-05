#!/usr/bin/env python3
"""Drive a REAL interactive ash (zsh -fi) on a pty for same-shell tests.

Usage: ash_same_shell_pty.py ZSH WORKDIR ROOT OUT

The driver feeds three lines to the shell: set a cwd-bearing prompt, source
ash/ash.zsh, then source the zsh regression script. It writes every byte the
pane produced to OUT so the wrapper can assert the prompt redrew from the new
state after the agent command.
"""
import os
import pty
import select
import subprocess
import sys
import time


def main():
    zsh, workdir, root, outfile = sys.argv[1:5]
    master, slave = pty.openpty()
    env = os.environ.copy()
    env["TERM"] = "xterm"
    proc = subprocess.Popen([zsh, "-fi"], stdin=slave, stdout=slave,
                            stderr=slave, env=env, cwd=workdir)
    os.close(slave)
    out = bytearray()

    def pump(seconds):
        end = time.time() + seconds
        while time.time() < end:
            ready, _, _ = select.select([master], [], [], 0.05)
            if not ready:
                continue
            try:
                data = os.read(master, 65536)
            except OSError:
                return
            if not data:
                return
            out.extend(data)

    def send(line):
        os.write(master, (line + "\n").encode())
        pump(0.4)

    pump(1.0)
    send("PROMPT='ASH:%~%# '")
    send("source %s/ash/ash.zsh" % root)
    send("source %s/ash/same-shell-test.zsh" % root)

    result = os.path.join(workdir, "result.same")
    for _ in range(300):
        if os.path.exists(result):
            break
        pump(0.1)
    pump(1.0)
    send("exit")
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
    pump(0.2)
    os.close(master)
    with open(outfile, "wb") as f:
        f.write(bytes(out))
    return proc.returncode


if __name__ == "__main__":
    sys.exit(main())
