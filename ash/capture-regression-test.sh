#!/bin/sh
# Real pty regression for in-memory command capture in the ash zsh fork.
#
#   ./ash/capture-regression-test.sh [path-to-Src/zsh]
#
# Drives ONE interactive ash on a pty through plain commands, a mixed agent
# turn, top, clear and nvim. Asserts fd 1/2 stay on the owner tty after each
# step, output stays visible, agent output is handed back in memory, no
# /tmp/ash-cap-* file is created and the TUI neither dies nor leaks fds.
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
ZSH=${1:-$ROOT/Src/zsh}
case "$ZSH" in
  /*) ;;
  *)  ZSH="$(pwd)/$ZSH" ;;
esac
[ -x "$ZSH" ] || { printf 'capture: zsh not executable: %s\n' "$ZSH" >&2; exit 1; }

BASE=${TMPDIR:-/home/$(id -un)}
mkdir -p "$BASE"
WORK=$(mktemp -d "$BASE/ash-capture-regression.XXXXXX")
trap 'rm -rf "$WORK"' EXIT INT TERM

python3 "$ROOT/tools/ash_capture_pty.py" "$ZSH" "$WORK" "$ROOT" || {
  printf 'capture: pty assertions failed; pane output follows\n' >&2
  tail -100 "$WORK/pty.out" >&2 2>/dev/null || :
  exit 1
}

printf 'ALL_CAPTURE_REGRESSION_TESTS_PASSED\n'
