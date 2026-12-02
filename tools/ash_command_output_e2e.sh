#!/usr/bin/env sh
# Real end-to-end regression for integrated command output in the transcript.
#
# An owner-typed plain `make` on the red C toy project is followed by a
# plain-language query.  Assert that the sink command_end carries the red
# compiler output and that the REAL provider request body (an ordered
# messages array) carries the same compiler text in a chronological tool
# element.  No ASH_FAKE_REPLY: a real local HTTP call is made.
#
#   ./tools/ash_command_output_e2e.sh ./Src/zsh
set -eu

ZSH=${1:-./Src/zsh}
case "$ZSH" in
  /*) ;;
  *)  ZSH="$(pwd)/$ZSH" ;;
esac
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
TOY=${ASH_LEDGER_TOY:-/tmp/opencode/ash-ledger}
WORK=$(mktemp -d /tmp/opencode/ash-cmdout-e2e.XXXXXX)
trap 'rm -rf "$WORK"' EXIT INT TERM
PORT=$(( 19000 + ($$ % 1000) ))
LOG="$WORK/bodies.jsonl"

mkdir -p "$WORK/sink" "$WORK/sessions" "$WORK/proj" "$WORK/home"
cp -a "$TOY/." "$WORK/proj/"

export ASH_TRANSCRIPT_DIR="$WORK/sink"
export ASH_SESSIONS_DIR="$WORK/sessions"
export HOME="$WORK/home"
export ASH_SESSION=ash-cmdout-e2e
export ASH_SESSION_SHARED=1
export ASH_AGENT_ENABLED=1
export ASH_LEVEL=L3
export ASH_TURNS=2
export ASH_PROVIDER=custom
export ASH_BASE_URL="http://127.0.0.1:$PORT/v1"
export ASH_KEY=LOCAL-TEST-KEY
export ASH_MODEL=local/mock
export ASH_ASK_TIMEOUT=20
unset ASH_FAKE_REPLY ASH_OFFLINE

cat > "$WORK/mock.py" <<'PY'
import json, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
LOG = sys.argv[2]
class H(BaseHTTPRequestHandler):
    def do_POST(self):
        n = int(self.headers.get('Content-Length', 0))
        body = self.rfile.read(n).decode()
        with open(LOG, 'a') as f:
            f.write(body + '\n')
        if self.path.endswith('/messages'):
            out = {'content': [{'type': 'text', 'text': 'reply: I see the errors\ndone'}]}
        else:
            out = {'choices': [{'message': {'content': 'reply: I see the errors\ndone'}}]}
        data = json.dumps(out).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)
    def log_message(self, *a):
        pass
HTTPServer(('127.0.0.1', int(sys.argv[1])), H).serve_forever()
PY
python3 "$WORK/mock.py" "$PORT" "$LOG" &
MOCK=$!
sleep 1

# loop()/script-file seam, the same one an interactive shell uses.
printf 'make\n' > "$WORK/make.zsh"
(cd "$WORK/proj" && "$ZSH" -f "$WORK/make.zsh") \
    > "$WORK/make.out" 2> "$WORK/make.err" || true

cat > "$WORK/query.zsh" <<EOS
source "$ROOT/ash/ash.zsh"
ash-ask 'fix the ledger build and run the test'
EOS
(cd "$WORK/proj" && "$ZSH" -f "$WORK/query.zsh") \
    > "$WORK/query.out" 2> "$WORK/query.err" || true

kill "$MOCK" 2>/dev/null || :
wait "$MOCK" 2>/dev/null || :

python3 - "$WORK/sink/ash-cmdout-e2e.jsonl" "$LOG" <<'PY'
import json, sys
sink, log = sys.argv[1:3]
rows = [json.loads(l) for l in open(sink, encoding='utf-8') if l.strip()]
bodies = [l.strip() for l in open(log, encoding='utf-8') if l.strip()]

ends = [r for r in rows if r.get('kind') == 'command_end']
assert ends, 'no command_end sink record'
errs = [r for r in ends if 'implicit declaration of function' in r.get('output', '')]
assert errs, 'plain make-red compiler output missing from sink command_end'
print('PASS sink command_end carries the red compiler output (%d chars)'
      % len(errs[0]['output']))

assert bodies, 'no provider request body captured'
obj = json.loads(bodies[-1])
msgs = obj.get('messages', [])
assert len(msgs) > 2, 'messages array not reconstructed as ordered turns'
body = bodies[-1]
assert 'implicit declaration of function' in body, 'compiler text absent from array'
assert 'command: make' in body, 'plain command not a tool element'
assert 'fix the ledger build and run the test' in body, 'query input absent'
print('PASS provider body has %d ordered messages elements' % len(msgs))
print('PASS compiler text, command text and query input all present')

def pos(s):
    return body.find(s)
order = [pos('implicit declaration of function'),
         pos('fix the ledger build and run the test')]
assert all(x >= 0 for x in order) and order == sorted(order), order
print('PASS tool element precedes query input (chronological)')
print('PASS no ASH_FAKE_REPLY used, real local HTTP call made')
PY
