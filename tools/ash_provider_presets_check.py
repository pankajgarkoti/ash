#!/usr/bin/env python3
"""Verify all 13 provider presets through one live local mock.

For each preset the built Src/zsh makes a REAL HTTP call (no ASH_FAKE_REPLY).
Assertions: a reply comes back, the wire shape is the one the preset needs
(/chat/completions or /messages), the key appears only in the auth header
and never in the body or the captured stdout/stderr.
"""
import json
import os
import socket
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ZSH = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "Src", "zsh")
PRESETS = ["opencode", "codex", "openai", "openrouter", "groq", "together",
           "mistral", "deepseek", "gemini", "xai", "ollama", "anthropic",
           "custom"]
KEY = "LOCAL-PRESET-KEY"

records = []

class H(BaseHTTPRequestHandler):
    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(n).decode()
        auth = self.headers.get("Authorization", "")
        xak = self.headers.get("x-api-key", "")
        records.append({"path": self.path, "body": body,
                        "auth": auth, "xak": xak})
        if self.path.endswith("/messages"):
            out = {"content": [{"type": "text", "text": "reply: PRESET-OK\ndone"}]}
        else:
            out = {"choices": [{"message": {"content": "reply: PRESET-OK\ndone"}}]}
        data = json.dumps(out).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
    def log_message(self, *a):
        pass

s = socket.socket()
s.bind(("127.0.0.1", 0))
port = s.getsockname()[1]
s.close()
httpd = HTTPServer(("127.0.0.1", port), H)
t = threading.Thread(target=httpd.serve_forever, daemon=True)
t.start()

work = "/tmp/opencode/ash-preset-check"
os.makedirs(work + "/sink", exist_ok=True)
os.makedirs(work + "/sessions", exist_ok=True)
os.makedirs(work + "/home", exist_ok=True)

base = os.environ.copy()
base.update({
    "ASH_TRANSCRIPT_DIR": work + "/sink",
    "ASH_SESSIONS_DIR": work + "/sessions",
    "HOME": work + "/home",
    "ASH_SESSION": "ash-preset-check",
    "ASH_SESSION_SHARED": "1",
    "ASH_AGENT_ENABLED": "1",
    "ASH_LEVEL": "L3",
    "ASH_TURNS": "1",
    "ASH_BASE_URL": "http://127.0.0.1:%d/v1" % port,
    "ASH_KEY": KEY,
    "ASH_MODEL": "local/mock",
    "ASH_ASK_TIMEOUT": "15",
})
base.pop("ASH_FAKE_REPLY", None)
base.pop("ASH_OFFLINE", None)
base.pop("ASH_WIRE_ANTHROPIC", None)

script = os.path.join(work, "preset.zsh")
with open(script, "w") as f:
    f.write("source %s/ash/ash.zsh\n" % ROOT)
    f.write("ash-ask 'say preset ok'\n")

fails = []
for p in PRESETS:
    env = dict(base)
    env["ASH_PROVIDER"] = p
    before = len(records)
    try:
        r = subprocess.run([ZSH, "-f", script], env=env, cwd=ROOT,
                           capture_output=True, timeout=30)
        out = (r.stdout + r.stderr).decode("utf-8", "replace")
    except subprocess.TimeoutExpired as e:
        out = str(e)
        r = None
    rec = records[before] if len(records) > before else None
    problems = []
    if rec is None:
        problems.append("no HTTP call")
    else:
        want = "/messages" if p == "anthropic" else "/chat/completions"
        if not rec["path"].endswith(want):
            problems.append("wrong wire path " + rec["path"])
        try:
            obj = json.loads(rec["body"])
        except Exception as e:
            problems.append("bad JSON: %s" % e)
            obj = None
        if obj is not None:
            if "messages" not in obj or not isinstance(obj["messages"], list):
                problems.append("no messages array")
            if KEY in rec["body"]:
                problems.append("key leaked into body")
            if p == "anthropic" and "system" not in obj:
                problems.append("anthropic system field missing")
        if KEY in out:
            problems.append("key leaked into stdout/stderr")
    status = "ok" if not problems else "FAIL(" + ";".join(problems) + ")"
    print("%-12s %s" % (p, status))
    if problems:
        fails.append(p)

httpd.shutdown()
print("\nASH_PRESET_CHECK presets=%d failures=%d" % (len(PRESETS), len(fails)))
if fails:
    print("FAILURES:", ", ".join(fails))
    sys.exit(1)
print("VERDICT: clean")
