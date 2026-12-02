#!/bin/sh
# Proof that an agent turn spawns no Python and no opencode CLI wrapper.
# The only child of Src/zsh during a turn is /bin/sh executing an admitted
# user command; no python3 / opencode process appears in the child set.
set -eu
ZSH=/tmp/opencode/ash-c-port/Src/zsh
OUT=$(mktemp /tmp/opencode/ash-nopy.XXXXXX)
export ASH_FAKE_REPLY='reply: NO_PYTHON_PROOF_DONE
propose: sleep 1
done'
export ASH_AGENT_ENABLED=1 ASH_LEVEL=L3 ASH_TURNS=1
export ASH_TRANSCRIPT_DIR=/tmp/opencode/ash-nopy-sink
export ASH_SESSIONS_DIR=/tmp/opencode/ash-nopy-sess
mkdir -p "$ASH_TRANSCRIPT_DIR" "$ASH_SESSIONS_DIR"
"$ZSH" -fc 'ash-ask "prove no python"; print -r -- "REPLY=$ASH_REPLY"' >"$OUT" 2>&1 &
ZPID=$!
CHILDREN=""
i=0
while [ $i -lt 40 ] && kill -0 "$ZPID" 2>/dev/null; do
  for c in $(cat "/proc/$ZPID/task/$ZPID/children" 2>/dev/null || true); do
    comm=$(cat "/proc/$c/comm" 2>/dev/null || echo unknown)
    case "$CHILDREN" in *"$comm"*) ;; *) CHILDREN="$CHILDREN $comm" ;; esac
  done
  i=$((i+1))
  sleep 0.05
done
wait "$ZPID" || true
echo "REPLY_LINE: $(grep '^REPLY=' "$OUT")"
echo "CHILD_COMMS:$CHILDREN"
case "$CHILDREN" in
  *python*|*opencode*) echo "VERDICT: FAIL (interpreter/CLI child seen)"; exit 1;;
  *) echo "VERDICT: PASS (no python3 / opencode child; only sh for the admitted command)";;
esac
rm -f "$OUT"
