#!/bin/sh
# Real pty regression for Enter during a running ash turn.
#
#   ./ash/enter-busy-regression-test.sh [path-to-Src/zsh]
#
# Opens an interactive ash, sends a conversational query, presses Enter 8 times
# while the turn runs and types a plain command too. Asserts one query, one
# final reply, one done, no late execution, and normal input afterwards.
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
ZSH=${1:-$ROOT/Src/zsh}
case "$ZSH" in
  /*) ;;
  *)  ZSH="$(pwd)/$ZSH" ;;
esac
[ -x "$ZSH" ] || { printf 'enter-busy: zsh not executable: %s\n' "$ZSH" >&2; exit 1; }

BASE=${TMPDIR:-/home/$(id -un)}
mkdir -p "$BASE"
WORK=$(mktemp -d "$BASE/ash-enter-busy.XXXXXX")
trap 'rm -rf "$WORK"' EXIT INT TERM

python3 -u "$ROOT/tools/ash_enter_busy_pty.py" "$ZSH" "$WORK" "$ROOT" || {
  printf 'enter-busy: pty assertions failed; pane output follows\n' >&2
  tail -100 "$WORK/pty.out" >&2 2>/dev/null || :
  exit 1
}

printf 'ALL_ENTER_BUSY_REGRESSION_TESTS_PASSED\n'
