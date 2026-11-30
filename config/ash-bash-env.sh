# Source this from BASH_ENV for non-interactive bash (plain `ssh host 'cmd'`).
# The DEBUG trap is a stock bash hook: it fires before each simple command even
# with no PTY, so ash-ask has real transcript context. The trap skips ash's own
# commands, so nothing double-records and nothing recurses.
_ash_env_dir=$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
. "$_ash_env_dir/ash-env.sh"

_ash_ni_debug() {
  local cmd="$BASH_COMMAND"
  case "$cmd" in
    ash-run*|ash-ask*|_ash_ni*|*ash_sink.py*|*ash_ni.py*) return 0 ;;
  esac
  [ -z "$cmd" ] && return 0
  python3 "$ASH_ROOT/src/ash_ni.py" log --session "$ASH_SESSION" \
    --text "$cmd" >/dev/null 2>&1 || true
}
trap _ash_ni_debug DEBUG
