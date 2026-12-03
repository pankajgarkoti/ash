# Packaged router baseline, measured 3 Dec 2026

Router under test: the C builtin `ash-route` in `/tmp/opencode/ash-oc-router/Src/zsh`
(`zsh 5.9.999.3-test [x86_64-pc-linux-gnu]`). Weights are the committed artifacts
`models/owner-classical.json`, `models/owner-tinylm.json` and `models/owner-cnn.pt`,
baked into `Src/ash_router_model.h` by `tools/export_router.py`. No Python model and
no freshly retrained stand-in was used.

## Exact commands

```sh
cd /tmp/opencode/ash-oc-router
./configure
make -j4
./Src/zsh --version
python3 - <<'PY'
import json
recs = [json.loads(l) for l in open('data/eval-v2.jsonl', encoding='utf-8')]
with open('/tmp/opencode/eval-v2-honest.jsonl', 'w', encoding='utf-8') as f:
    for r in recs:
        if r.get('source') != 'public-squad':
            f.write(json.dumps(r) + '\n')
PY
python3 tools/route_eval.py data/eval-v2.jsonl /tmp/opencode/eval-v2-honest.jsonl \
  data/eval-v2-probe.jsonl --zsh ./Src/zsh --tag baseline
```

`tools/route_eval.py` feeds each text as one NUL-delimited argv element to
`while IFS= read -r -d "" line; do ash-route "$line"; done` in one built zsh
process, then counts `DECISION` lines against the JSONL labels.
`ASH_TRANSCRIPT_DIR` points at a scratch directory under `/tmp/opencode/`.
The builtin caps a line at `ASH_MAX_QUERY=2000` bytes; that shipped cap applies
unchanged to these numbers.

## Results

| slice | n | gold query | gold command | query->command FN | command->query FP | accuracy |
|---|---:|---:|---:|---:|---:|---:|
| `data/eval-v2.jsonl` (full) | 4567 | 2000 | 2567 | 191 (0.0955) | 12 (0.0047) | 0.9556 |
| honest, non-SQuAD (`source != public-squad`) | 2636 | 69 | 2567 | 6 (0.0870) | 12 (0.0047) | 0.9932 |
| `data/eval-v2-probe.jsonl` | 2264 | 0 | 2264 | 0 | 8 (0.0035) | 0.9965 |

Raw decisions and error lists: `/tmp/opencode/baseline-eval-v2.json`,
`/tmp/opencode/baseline-eval-v2-honest.json`, `/tmp/opencode/baseline-eval-v2-probe.json`.

The severe live failures reproduce on the shipped binary:

```sh
./Src/zsh -fc 'ash-route "Read /tmp/ob/myy/b.md and do it."'   # LABEL command
./Src/zsh -fc 'ash-route "stat rep?"'                          # LABEL command, ? then globbed by zsh
```

Error shape: 185 of the 191 full-eval false negatives are SQuAD trivia questions.
The honest slice has adversarial natural-language requests labelled command
(`rename all log files with todays date`, `find files modified yesterday`,
`list all files sorted by size`, `remove all stopped containers`) plus 2
orch-brief queries. The 12 honest false positives are mostly short unfamiliar
command names (`nvidia-smi`, `byobu`, `qmake`, `lsblk`) that the CNN upgrades
to query.
