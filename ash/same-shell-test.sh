#!/bin/sh
# Real-interactive ash regression for same-shell agent commands.
#
#   ./ash/same-shell-test.sh [path-to-Src/zsh]
#
# Drives `zsh -fi` on a pty. The fake reply proposes a cd, an export, a plain
# command whose output must be captured, and `false` whose real exit must be 1.
# After the turn, a normal zsh command in the SAME process records cwd and the
# exported variable. The zsh prompt must also redraw from the new directory.
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
ZSH=${1:-$ROOT/Src/zsh}
case "$ZSH" in
  /*) ;;
  *)  ZSH="$(pwd)/$ZSH" ;;
esac
[ -x "$ZSH" ] || { printf 'same-shell: zsh not executable: %s\n' "$ZSH" >&2; exit 1; }

BASE=${TMPDIR:-/tmp/opencode}
WORK=$(mktemp -d "$BASE/ash-same-shell.XXXXXX")
trap 'rm -rf "$WORK"' EXIT INT TERM
mkdir -p "$WORK/sink" "$WORK/sessions" "$WORK/start"

export ASH_TRANSCRIPT_DIR="$WORK/sink"
export ASH_SESSIONS_DIR="$WORK/sessions"
export ASH_SESSION=ash-same-shell-test
export ASH_SESSION_SHARED=1
export ASH_AGENT_ENABLED=1
export ASH_LEVEL=L1
export ASH_TURNS=1
export ASH_SMOKE_ZLE=1
export ASH_SAME_TEST_DIR="$WORK"
export ASH_SAME_EXPECT=PERSISTED-SAME-SHELL
# ASH_SAME_MARK is deliberately NOT set in the parent: it must come from the
# agent's export inside this shell, not from the wrapper's environment.
unset ASH_SAME_MARK
# No spinner/background job: keep the pane output deterministic.
ASH_FAKE_REPLY=$(printf "reply: same-shell-ok\npropose: cd /tmp\npropose: export ASH_SAME_MARK=%s\npropose: printf CAPTURE-CHECK\npropose: cat > \"\$ASH_SAME_TEST_DIR/heredoc.txt\" <<'HD-END'\nfirst line\nreply: inside heredoc\nHD-END\npropose: false" "$ASH_SAME_EXPECT")
export ASH_FAKE_REPLY

python3 "$ROOT/tools/ash_same_shell_pty.py" "$ZSH" "$WORK/start" "$ROOT" \
  "$WORK/pty.out" || { printf 'same-shell: pty driver failed\n' >&2; exit 1; }

python3 - "$WORK" <<'PY' || { printf 'FAIL same-shell assertions\n' >&2; exit 1; }
import json
import os
import sys

work = sys.argv[1]
result = open(os.path.join(work, "result.same"), encoding="utf-8").read().strip()
report = open(os.path.join(work, "report.same"), encoding="utf-8").read().strip()
out = open(os.path.join(work, "pty.out"), encoding="utf-8", errors="replace").read()

expect_after = "AFTER=/tmp|PERSISTED-SAME-SHELL"
assert result == expect_after, (result, expect_after)
assert "START=" + os.path.join(work, "start") in report, report
assert expect_after in report, report
print("  same-process cwd and export:", result)

path = os.path.join(work, "sessions", "ash-same-shell-test", "transcript.jsonl")
rows = [json.loads(line) for line in open(path, encoding="utf-8") if line.strip()]
acts = [r for r in rows if r.get("kind") == "agent_exec"]
assert any(r.get("command") == "cd /tmp" and r.get("exit_code") == 0
           for r in acts), acts
assert any(r.get("command") == "printf CAPTURE-CHECK"
           and r.get("output") == "CAPTURE-CHECK" for r in acts), acts
assert any(r.get("command") == "false" and r.get("exit_code") == 1
           for r in acts), acts
print("  captured output and real failing exit:",
      [(r["command"], r["exit_code"], r.get("output")) for r in acts])

hd = open(os.path.join(work, "heredoc.txt"), encoding="utf-8").read()
assert hd == "first line\nreply: inside heredoc\n", repr(hd)
print("  byte-exact heredoc:", repr(hd))

assert "ASH:/tmp%" in out, out[-2000:]
print("  prompt redrew from /tmp after the agent command")
PY

printf 'ALL_SAME_SHELL_TESTS_PASSED\n'
