#!/usr/bin/env python3
"""Build a self-contained, replayable launch preview from real VM transcripts.

Reads a raw transcript dump produced by:
  ssh -p 2222 pilot@127.0.0.1 'cd ~/.local/state/ash/sessions && for f in ...; do
    echo "=== $f ==="; cat "$f.jsonl"; done' > raw.txt

Writes launch-preview.html next to this script. No network, no assets, no secrets:
every line is already redacted by ash's clean_and_redact before it reaches the sink.
"""
import html
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
RAW = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else pathlib.Path("/tmp/opencode/ash-preview/raw.txt")
OUT = HERE / "launch-preview.html"

KIND_CLASS = {
    "command_start": "cmd",
    "command_end": "done",
    "agent_query": "query",
    "agent_reply": "reply",
    "agent_action": "action",
    "agent_started": "sys",
}


def parse(raw):
    chapters = []
    name = None
    for line in raw.read_text().splitlines():
        if line.startswith("=== ") and line.endswith(" ==="):
            name = line[4:-4]
            chapters.append({"name": name, "events": []})
            continue
        if not line.strip() or not chapters:
            continue
        try:
            e = json.loads(line)
        except ValueError:
            continue
        chapters[-1]["events"].append(e)
    return [c for c in chapters if c["events"]]


def event_line(e):
    kind = e.get("kind", "")
    cls = KIND_CLASS.get(kind, "sys")
    if kind == "command_start":
        text = "$ " + str(e.get("text", ""))
    elif kind == "command_end":
        code = e.get("exit_code")
        ms = e.get("duration_ms")
        text = str(e.get("text", ""))
        if code is not None:
            text += f"   [exit {code}, {ms}ms]"
    elif kind == "agent_query":
        text = "ash-ask  " + str(e.get("text", ""))
    elif kind == "agent_reply":
        text = "ash_reply  " + str(e.get("text", e.get("reply", "")))
    elif kind == "agent_action":
        bits = [f"{k}={v}" for k, v in e.items()
                if k not in ("kind", "ts", "text") and v is not None]
        text = "ash_propose  " + " ".join(bits)
        if e.get("text"):
            text += "  " + str(e["text"])
    else:
        text = str(e.get("text", ""))
    return f'<span class="{cls}">{html.escape(text)}</span>'


def main():
    chapters = parse(RAW)
    total = sum(len(c["events"]) for c in chapters)
    data = [
        {
            "name": c["name"],
            "lines": [event_line(e) for e in c["events"]],
        }
        for c in chapters
    ]
    payload = json.dumps(data)
    doc = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<title>ash · live validation replay</title>
<style>
:root{--bg:#0b0d10;--panel:#12161b;--line:#232a33;--fg:#d8e0e8;--dim:#6d7b89;
--cmd:#8fa0b2;--done:#7fd1a0;--query:#79c6e8;--reply:#f0e6c8;--action:#e8b46a;--sys:#9d8fd1}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);
font:14px/1.65 ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;padding:34px}
.wrap{max-width:980px;margin:0 auto}
header{display:flex;align-items:baseline;justify-content:space-between;
border-bottom:1px solid var(--line);padding-bottom:18px;margin-bottom:22px}
h1{font-size:20px;letter-spacing:.14em;font-weight:600;margin:0;text-transform:uppercase}
.sub{color:var(--dim);font-size:12px}
.stats{display:flex;gap:26px;margin:0 0 22px}
.stat{border-left:2px solid var(--line);padding-left:12px}
.stat b{display:block;font-size:22px;line-height:1.2;font-weight:600}
.stat span{color:var(--dim);font-size:11px;letter-spacing:.1em;text-transform:uppercase}
.bar{height:3px;background:var(--line);margin-bottom:16px;border-radius:2px;overflow:hidden}
.bar i{display:block;height:100%;width:0;background:var(--query);transition:width .18s linear}
.window{background:var(--panel);border:1px solid var(--line);border-radius:10px;overflow:hidden;
box-shadow:0 18px 50px rgba(0,0,0,.45)}
.titlebar{display:flex;align-items:center;gap:7px;padding:11px 14px;background:#171c22;
border-bottom:1px solid var(--line);color:var(--dim);font-size:11px}
.dot{width:9px;height:9px;border-radius:50%;background:#323a44}
.titlebar .name{margin-left:10px;letter-spacing:.08em}
.term{padding:20px 22px;min-height:430px;max-height:430px;overflow:auto;white-space:pre-wrap;
word-break:break-word}
.line{opacity:0;transform:translateY(4px);transition:opacity .22s,transform .22s}
.line.on{opacity:1;transform:none}
.cmd{color:var(--cmd)}.done{color:var(--done)}.query{color:var(--query)}
.reply{color:var(--reply)}.action{color:var(--action)}.sys{color:var(--sys)}
.controls{display:flex;gap:10px;align-items:center;margin-top:16px}
button{background:#171c22;color:var(--fg);border:1px solid var(--line);border-radius:6px;
padding:7px 15px;font:inherit;cursor:pointer}
button:hover{border-color:var(--query)}
.hint{color:var(--dim);font-size:11px;margin-left:auto}
footer{margin-top:28px;border-top:1px solid var(--line);padding-top:14px;color:var(--dim);font-size:11px}
a{color:var(--query);text-decoration:none}
</style></head><body><div class="wrap">
<header><h1>ash · live validation</h1><div class="sub">real shell transcript, disposable VM, 1 Dec 2026</div></header>
<div class="stats">
<div class="stat"><b>__CHAPTERS__</b><span>recorded sessions</span></div>
<div class="stat"><b>__LINES__</b><span>sink events</span></div>
<div class="stat"><b>L0–L3</b><span>policy gate</span></div>
<div class="stat"><b>0</b><span>secret leaks</span></div>
</div>
<div class="bar"><i id="progress"></i></div>
<div class="window"><div class="titlebar"><span class="dot"></span><span class="dot"></span>
<span class="dot"></span><span class="name" id="chapter"></span></div>
<div class="term" id="term"></div></div>
<div class="controls"><button id="play">pause</button><button id="restart">replay</button>
<span class="hint">captured from pilot@magi-test, redacted by ash before the sink</span></div>
<footer>Source: VM session JSONL · full report <a href="live-vm-validation.md">live-vm-validation.md</a>
· PRs <a href="https://github.com/pankajgarkoti/ash/pull/9">#9</a> and
<a href="https://github.com/pankajgarkoti/ash/pull/10">#10</a> · snapshot, refreshed from the soak evidence.</footer>
</div><script>
const chapters=__DATA__;
const term=document.getElementById('term'),bar=document.getElementById('progress'),
      label=document.getElementById('chapter'),play=document.getElementById('play');
let ci=0,li=0,running=true,timer=null;
function renderChapter(){
  term.innerHTML='';label.textContent=chapters[ci].name+' · '+chapters[ci].lines.length+' events';
  chapters[ci].lines.forEach((l,i)=>{const d=document.createElement('div');d.className='line';
    d.id='l'+i;d.innerHTML=l;term.appendChild(d);});li=0;
}
function step(){
  if(li>=chapters[ci].lines.length){
    if(ci<chapters.length-1){ci++;renderChapter();}
    else{ci=0;renderChapter();}
    return;
  }
  const el=document.getElementById('l'+li);if(el){el.classList.add('on');
    term.scrollTop=term.scrollHeight;}
  li++;bar.style.width=((ci+li/chapters[ci].lines.length)/chapters.length*100)+'%';
}
function tick(){if(running)step();}
renderChapter();timer=setInterval(tick,260);
play.onclick=()=>{running=!running;play.textContent=running?'pause':'play';};
document.getElementById('restart').onclick=()=>{ci=0;renderChapter();bar.style.width='0';};
</script></body></html>"""
    doc = (doc.replace("__CHAPTERS__", str(len(chapters)))
              .replace("__LINES__", str(total))
              .replace("__DATA__", payload))
    OUT.write_text(doc)
    print(f"wrote {OUT} ({len(chapters)} chapters, {total} events, {len(doc)} bytes)")


if __name__ == "__main__":
    main()
