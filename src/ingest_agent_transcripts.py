"""Build a command-class corpus from shell tool calls in agent transcripts.

Sources (read-only):
  - opencode: ~/.local/share/opencode/opencode.db, session_part WHERE type='tool'
    AND json_extract(data,'$.name')='shell'; command in state.input.command.
  - Claude Code: ~/.local/projects/*/*.jsonl (tool_use with bash-like names).

Every command is labelled `command` (it was executed as a shell command).
All text passes through redact.clean_and_redact before being written.
Split by SESSION so a session's commands never land in both train and test.

Usage:
  python3 src/ingest_agent_transcripts.py --out data/agent_commands.jsonl [--limit N]
"""
import argparse, json, os, sqlite3, sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from redact import clean_and_redact  # noqa: E402

HOME = Path.home()
OPENCODE_DB = HOME / ".local/share/opencode/opencode.db"
CLAUDE_DIR = HOME / ".claude/projects"


def opencode_rows(limit=None):
    if not OPENCODE_DB.exists():
        return
    c = sqlite3.connect(f"file:{OPENCODE_DB}?mode=ro", uri=True)
    q = """SELECT session_id, data FROM session_part
           WHERE type='tool' AND json_extract(data,'$.name')='shell'"""
    for sid, raw in c.execute(q):
        try:
            d = json.loads(raw)
            cmd = ((d.get('state') or {}).get('input') or {}).get('command') or ''
        except Exception:
            continue
        if cmd:
            yield sid, cmd
    c.close()


def claude_rows(limit=None):
    if not CLAUDE_DIR.exists():
        return
    for f in CLAUDE_DIR.rglob('*.jsonl'):
        sid = str(f)
        with f.open(errors='replace') as fh:
            for line in fh:
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                msg = d.get('message') or {}
                for block in (msg.get('content') or []):
                    if not isinstance(block, dict) or block.get('type') != 'tool_use':
                        continue
                    name = str(block.get('name', '')).lower()
                    if name in ('bash', 'shell', 'execute', 'run'):
                        inp = block.get('input') or {}
                        cmd = inp.get('command') or inp.get('cmd') or ''
                        if cmd:
                            yield sid, cmd


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default='data/agent_commands.jsonl')
    ap.add_argument('--limit', type=int, default=0)
    a = ap.parse_args()
    seen, n, out = set(), 0, []
    for source, fn in (('opencode', opencode_rows), ('claude', claude_rows)):
        try:
            it = fn()
        except Exception:
            continue
        for sid, cmd in it:
            clean = clean_and_redact(cmd)
            if not clean or clean in seen:
                continue
            seen.add(clean)
            out.append({'text': clean, 'label': 'command',
                        'source': f'agent-{source}', 'session': sid})
            n += 1
            if a.limit and n >= a.limit:
                break
        if a.limit and n >= a.limit:
            break
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    with open(a.out, 'w') as f:
        for r in out:
            f.write(json.dumps(r) + '\n')
    print(f"wrote {len(out)} redacted command lines to {a.out}")


if __name__ == '__main__':
    main()
