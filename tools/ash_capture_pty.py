#!/usr/bin/env python3
"""Real-interactive regression for ash's in-memory capture.

Usage: ash_capture_pty.py ZSH WORKDIR ROOT

Drives one `zsh -fi` on a pty through plain commands, a mixed agent turn,
a full-screen program and a live program. After every step it reads
/proc/<pid>/fd/1 and /fd/2 from OUTSIDE the shell and asserts they still
resolve to the owner's pty. It also asserts:

  * `clear` bytes reach the pane (memfd replay), not a capture file;
  * `top -b -n 1` output is relayed to the pane from a shell-owned pty;
  * agent command output is returned to the agent as an in-memory string;
  * `nvim --clean` gets a real tty, exits on :qa!, and causes no SIGABRT;
  * no /tmp/ash-cap-* file appears during the whole run.
"""
import glob
import json
import os
import pty
import select
import subprocess
import sys
import time

ZSH, WORK, ROOT = sys.argv[1:4]
TTY_PREFIXES = ("/dev/pts/", "/dev/tty")


def check(cond, why):
    if not cond:
        raise AssertionError(why)
    print("  ok:", why)


def coredumps():
    try:
        p = subprocess.run(["coredumpctl", "list", "--no-pager"],
                           capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if p.returncode != 0:
        return None
    return sum(1 for line in p.stdout.splitlines() if "/usr/bin/nvim" in line)


caps_before = set(glob.glob("/tmp/ash-cap-*"))
cores_before = coredumps()

master, slave = pty.openpty()
env = os.environ.copy()
env.update({
    "TERM": "xterm-256color",
    "TMPDIR": os.environ.get("TMPDIR", "/home/pankajgarkoti/tmp-ashcapfix"),
    "HOME": WORK,
    "XDG_CONFIG_HOME": os.path.join(WORK, "xdg"),
    "ASH_TRANSCRIPT_DIR": os.path.join(WORK, "sink"),
    "ASH_SESSIONS_DIR": os.path.join(WORK, "sessions"),
    "ASH_SESSION": "ash-capture-regression",
    "ASH_SESSION_SHARED": "1",
    "ASH_AGENT_ENABLED": "1",
    "ASH_LEVEL": "L3",
    "ASH_TURNS": "1",
    "ASH_FAKE_REPLY": (
        "reply: in-memory turn done\n"
        "propose: print INMEM-OUTPUT\n"
        "propose: false\n"
        "propose: yes | head -1\n"
        "propose: cat > \"$ASH_TESTDIR/heredoc.txt\" <<'HD-END'\n"
        "first line\n"
        "reply: inside heredoc\n"
        "HD-END\n"
    ),
    "ASH_TESTDIR": WORK,
    "ASH_TEST_ZSH": ZSH,
})
for path in (env["ASH_TRANSCRIPT_DIR"], env["ASH_SESSIONS_DIR"],
             env["XDG_CONFIG_HOME"]):
    os.makedirs(path, exist_ok=True)
proc = subprocess.Popen([ZSH, "-fi"], stdin=slave, stdout=slave,
                        stderr=slave, env=env, cwd=WORK)
os.close(slave)
out = bytearray()


def pump(seconds):
    end = time.time() + seconds
    while time.time() < end:
        r, _, _ = select.select([master], [], [], 0.05)
        if not r:
            continue
        try:
            data = os.read(master, 65536)
        except OSError:
            return
        if not data:
            return
        out.extend(data)


def dump():
    with open(os.path.join(WORK, "pty.out"), "wb") as f:
        f.write(bytes(out))


def send(line, wait=0.8):
    os.write(master, (line + "\n").encode())
    pump(wait)
    dump()


pump(1.0)
send("PROMPT='P> '")
send("source %s/ash/ash.zsh" % ROOT)
send("print -r -- $$ > %s/pid" % WORK)
pid = int(open(os.path.join(WORK, "pid"), encoding="utf-8").read().strip())


def fds():
    return (os.readlink("/proc/%d/fd/1" % pid),
            os.readlink("/proc/%d/fd/2" % pid))


def assert_tty(where):
    one, two = fds()
    check(one.startswith(TTY_PREFIXES) and two.startswith(TTY_PREFIXES),
          "%s: fd1=%s fd2=%s are the owner tty" % (where, one, two))


assert_tty("baseline")
send("print -r -- VISIBLE-ONE")
check(b"VISIBLE-ONE" in bytes(out), "plain command output visible in pane")
assert_tty("after plain command")

send("clear")
check(b"\x1b[H" in bytes(out) and b"\x1b[3J" in bytes(out),
      "clear escape bytes replayed to pane from memory")
assert_tty("after clear")

send("exec >/dev/tty 2>/dev/tty; clear")
assert_tty("after owner exec redirection and clear")
check(bytes(out).count(b"\x1b[3J") >= 2,
      "clear after explicit exec redirection still writes to the pane")

send("top -b -n 1", 2.0)
check(b"top -" in bytes(out), "top -b output relayed to pane from shell pty")
assert_tty("after top")

send("ash-ask 'mixed command and failure turn'", 3.0)
check(b"in-memory turn done" in bytes(out), "final agent reply visible in pane")
check(bytes(out).count(b"INMEM-OUTPUT") == 1,
      "plain agent command output captured in memory, not printed twice")
assert_tty("after agent turn")

hd = open(os.path.join(WORK, "heredoc.txt"), encoding="utf-8").read()
check(hd == "first line\nreply: inside heredoc\n",
      "agent heredoc bytes are exact: %r" % hd)

path = os.path.join(WORK, "sessions", "ash-capture-regression",
                    "transcript.jsonl")
rows = [json.loads(line) for line in open(path, encoding="utf-8")
        if line.strip()]
acts = [r for r in rows if r.get("kind") == "agent_exec"]
check(any(r.get("command") == "print INMEM-OUTPUT"
          and r.get("output") == "INMEM-OUTPUT\n" for r in acts),
      "agent received INMEM-OUTPUT as an in-memory string")
check(any(r.get("command") == "false" and r.get("exit_code") == 1
          for r in acts), "real failing exit code preserved")
check(any(r.get("command") == "yes | head -1" for r in acts),
      "live agent command ran through the pty relay")
check(any(r.get("command", "").startswith("cat >")
          and "HD-END" in r.get("command", "") for r in acts),
      "heredoc proposal executed byte-exact")

# Same-shell state must survive capture: alias, function, export and option
# are created before an agent turn and used after it in the SAME zsh process.
send("alias zcapa='print ALIAS-OK'; zcapf() { print FN-OK }; "
     "export ZCAPE=EXPORT-OK; setopt INTERACTIVE_COMMENTS")
send("ash-ask 'same shell state check'")
send("zcapa; zcapf; print $ZCAPE; "
     "[[ -o interactivecomments ]] && print OPT-OK")
for tok in (b"ALIAS-OK", b"FN-OK", b"EXPORT-OK", b"OPT-OK"):
    check(tok in bytes(out), "same-shell state survived agent turn: %s"
          % tok.decode())
assert_tty("after same-shell state check")

send("print -r -- VISIBLE-TWO")
check(b"VISIBLE-TWO" in bytes(out), "output still visible after agent turn")
assert_tty("after post-agent plain command")

send("nvim --clean", 2.0)
check(proc.poll() is None, "shell alive with nvim running")
os.write(master, b":qa!\r")
pump(2.0)
check(proc.poll() is None, "shell alive after nvim exit")
assert_tty("after nvim exit")
send("print -r -- VISIBLE-THREE")
check(b"VISIBLE-THREE" in bytes(out), "pane visible after TUI exit")
assert_tty("after TUI exit and command")

# The original leak trigger: `exec` replaces the process, so no end hook
# runs in the new image. The pre-exec release must hand it the real tty.
pid2 = os.path.join(WORK, "pid2")
if os.path.exists(pid2):
    os.unlink(pid2)
send('exec "$ASH_TEST_ZSH" -f', 2.0)
send("print -r -- $$ > %s" % pid2, 0.8)
check(os.path.exists(pid2), "exec zsh: replacement shell started")
pid = int(open(pid2, encoding="utf-8").read().strip())
assert_tty("after exec zsh")
send("print -r -- VISIBLE-AFTER-EXEC")
check(b"VISIBLE-AFTER-EXEC" in bytes(out),
      "pane visible after exec zsh")

final_tty = fds()[0]
send("exit", 0.5)
try:
    proc.wait(timeout=10)
except subprocess.TimeoutExpired:
    proc.kill()
    proc.wait()
os.close(master)
with open(os.path.join(WORK, "pty.out"), "wb") as f:
    f.write(bytes(out))
check(proc.returncode == 0, "shell exited cleanly rc=%s" % proc.returncode)

new_caps = set(glob.glob("/tmp/ash-cap-*")) - caps_before
check(not new_caps, "no /tmp/ash-cap-* file created: %s" % sorted(new_caps))
cores_after = coredumps()
if cores_before is not None and cores_after is not None:
    check(cores_after == cores_before,
          "no new nvim SIGABRT core (before=%s after=%s)"
          % (cores_before, cores_after))

print("ALL_CAPTURE_PTY_ASSERTIONS_PASSED pid=%s tty=%s" % (pid, final_tty))
