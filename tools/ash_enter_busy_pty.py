#!/usr/bin/env python3
"""Real pty regression: input during a running ash turn is harmless.

Usage: ash_enter_busy_pty.py ZSH WORKDIR ROOT

Drives one interactive `zsh -fi` on a pty with a controlling terminal. A
routed conversational query is made slow by an agent proposal that runs
`sleep 3` after the first reply event is recorded. While that turn is still
running the harness sends bare Enters, a pasted plain-text line, a whole
command line and control keys. It then asserts exactly one agent_query, one
final agent_reply, one agent_done, one provider call, no late command event,
and no extra accepted ask lines. Finally it proves a plain command and a
second query still work after the busy turn ends.
"""
import glob
import json
import os
import pty
import select
import signal
import sys
import time

ZSH, WORK, ROOT = sys.argv[1:4]
SESSION = "ash-enter-busy-regression"
QUERY = "hello busytest"
REPLY = "BUSY-TURN-REPLY-ONE"

env = os.environ.copy()
env.update({
    "TERM": "xterm-256color",
    "HOME": WORK,
    "XDG_CONFIG_HOME": os.path.join(WORK, "xdg"),
    "ASH_TRANSCRIPT_DIR": os.path.join(WORK, "sink"),
    "ASH_SESSIONS_DIR": os.path.join(WORK, "sessions"),
    "ASH_SESSION": SESSION,
    "ASH_SESSION_SHARED": "1",
    "ASH_ROOT": os.path.expanduser("~/Desktop/code/ash"),
    "ASH_ZSH_ROOT": ROOT,
    "ASH_AGENT_ENABLED": "1",
    "ASH_LEVEL": "L1",
    "ASH_TURNS": "1",
    "NO_COLOR": "1",
    # FakeProvider is called once, emits one reply and one done, then the
    # bridge executes these proposals. The sleep keeps the turn busy after
    # the first reply text has already appeared in the transcript.
    "ASH_FAKE_REPLY": "reply: %s\npropose: sleep 3\npropose: false\n" % REPLY,
})
for path in (env["ASH_TRANSCRIPT_DIR"], env["ASH_SESSIONS_DIR"],
             env["XDG_CONFIG_HOME"]):
    os.makedirs(path, exist_ok=True)

# The build tree is not installed under /usr/local. Point the interactive
# shell at symlinks to its own modules so `zle -N` and bindkey are real ZLE,
# not stubs. `zsh -fi` skips rc files, so this is the first line typed.
mods = os.path.join(WORK, "mods", "zsh")
os.makedirs(mods, exist_ok=True)
for subdir in ("Zle", "Modules", "Builtins"):
    for built in glob.glob(os.path.join(ROOT, "Src", subdir, "*.so")):
        link = os.path.join(mods, os.path.basename(built))
        if not os.path.exists(link):
            os.symlink(built, link)

pid, master = pty.fork()
if pid == 0:
    os.chdir(WORK)
    os.execve(ZSH, [ZSH, "-fi"], env)
out = bytearray()
TRANSCRIPT = os.path.join(env["ASH_SESSIONS_DIR"], SESSION, "transcript.jsonl")


def check(cond, why):
    if not cond:
        raise AssertionError(why)
    print("  ok:", why)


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


def send(line, wait=0.2):
    os.write(master, (line + "\n").encode())
    pump(wait)
    dump()


def events():
    if not os.path.exists(TRANSCRIPT):
        return []
    return [json.loads(line) for line in open(TRANSCRIPT, encoding="utf-8")
            if line.strip()]


def wait_for(predicate, seconds, why):
    end = time.time() + seconds
    while time.time() < end:
        pump(0.1)
        if predicate():
            return
    dump()
    raise AssertionError("timed out: %s" % why)


pump(1.0)
send("module_path=(%s)" % os.path.dirname(mods))
send("zmodload zsh/zle", 1.0)
send("PROMPT='BUSYP> '", 0.5)
send("source %s/ash/ash.zsh" % ROOT, 0.5)
check(bytes(out).count(b"command not found: zle") == 0,
      "real ZLE widgets loaded from the build tree")

# Start one conversational turn. Plain text, no '?' force: the router must
# classify it as a query on its own.
os.write(master, (QUERY + "\n").encode())
wait_for(lambda: any(r.get("kind") == "agent_query" for r in events()),
         10, "agent_query for the first turn")
check(bytes(out).count(REPLY.encode()) == 0,
      "turn is still running: no final reply yet")

# The first reply is already in the transcript but the bridge is still busy
# executing its proposals. Send every kind of impatient input now.
wait_for(lambda: any(r.get("kind") == "agent_reply" for r in events()),
         10, "first agent_reply before the turn ends")
check(not any(r.get("kind") == "agent_done" for r in events()),
      "turn still running after the first reply")

late = os.path.join(WORK, "late.txt")
if os.path.exists(late):
    os.unlink(late)
for _ in range(8):
    os.write(master, b"\r")
os.write(master, b"pasted words during turn\n")
os.write(master, ("print -r -- LATE > %s\n" % late).encode())
os.write(master, b"\x01\x02\x05")  # ^A, ^B, ^E: cursor keys, no submit

wait_for(lambda: any(r.get("kind") == "agent_done" for r in events()),
         25, "agent_done for the first turn")
pump(3.0)  # any queued input would have fired by now
dump()

rows = events()
kinds = [r.get("kind") for r in rows]
check(kinds.count("agent_query") == 1,
      "exactly one agent_query after mixed busy input: %s" %
      kinds.count("agent_query"))
check(kinds.count("agent_done") == 1,
      "exactly one agent_done after mixed busy input: %s" %
      kinds.count("agent_done"))
check(kinds.count("agent_reply") == 1,
      "one provider call / agent_reply after mixed busy input: %s" %
      kinds.count("agent_reply"))
check(bytes(out).count(REPLY.encode()) == 1,
      "final reply block printed once, not once per Enter")
check(not os.path.exists(late),
      "plain command typed during the busy turn was not executed later")
check(not any("late.txt" in r.get("text", "") for r in rows),
      "late command left no command_start/end event")
check(bytes(out).count(("BUSYP> %s" % QUERY).encode()) <= 2,
      "busy input added no extra accepted ask lines")

# Normal input works again after the turn finishes.
post = os.path.join(WORK, "post.txt")
send("print -r -- POST > %s" % post, 1.0)
check(os.path.exists(post), "plain command works after the turn")
send("? second busytest", 2.0)
wait_for(lambda: sum(1 for r in events()
                     if r.get("kind") == "agent_done") == 2,
         25, "second query completes")
rows = events()
check(sum(1 for r in rows if r.get("kind") == "agent_query") == 2,
      "second query after the turn is accepted")
check(sum(1 for r in rows if r.get("kind") == "agent_done") == 2,
      "second query completes with its own agent_done")

os.kill(pid, signal.SIGKILL)
for _ in range(50):
    done, _ = os.waitpid(pid, os.WNOHANG)
    if done:
        break
    time.sleep(0.1)
else:
    raise AssertionError("shell did not exit after SIGKILL")
os.close(master)

print("ALL_ENTER_BUSY_PTY_TESTS_PASSED")
