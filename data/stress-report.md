# ash stress report (agent-driven campaign, local simulation)

- Simulated: 24.0h x 5000.0/h = 120000.0 lines (seed 7); wall-clock 19.4s. Corpus cycles deterministically.
- Train: data/synthetic_seed.jsonl, data/hard_cases.jsonl, data/voice_queries.jsonl, data/agent_commands.jsonl, data/system_docs.jsonl, data/opencode_queries.jsonl, data/opencode_commands.jsonl, data/bus_queries.jsonl, data/bus_commands.jsonl, data/public_queries.jsonl, data/public_commands.jsonl (274591 lines, command/query only). Eval = session/source-disjoint 20% holdout (68683 lines, 3877 sessions): no leakage.
- Eval files: data/agent_commands.jsonl, data/voice_queries.jsonl, data/hard_cases.jsonl
- Router: rules + Naive-Bayes (data/synthetic_seed.jsonl, data/hard_cases.jsonl, data/voice_queries.jsonl, data/agent_commands.jsonl, data/system_docs.jsonl, data/opencode_queries.jsonl, data/opencode_commands.jsonl, data/bus_queries.jsonl, data/bus_commands.jsonl, data/public_queries.jsonl, data/public_commands.jsonl vocab 99297, model 6733260 bytes).

## Headline (binary command/query lines)

- n=110778 (+6643 mixed tracked separately)
- accuracy=0.5937 fp=340 (rate 0.0059) fn=44670 (rate 0.8478)
- FP budget: <0.5% command->query. MISS — see FP clusters below.
- mixed->query: 1794/6643 (mixed should mostly stay shell at L1)

## Calibration (confidence vs accuracy)

- low<0.6: n=388 acc=0.4948
- mid0.6-0.8: n=1073 acc=0.4846
- high0.8-0.95: n=1960 acc=0.5821
- vhigh>=0.95: n=107357 acc=0.5954

## By source

- adversarial: n=106 fp=1 fn=0
- agent-claude: n=12291 fp=0 fn=0
- agent-opencode: n=315 fp=0 fn=0
- opencode-assistant: n=2428 fp=5 fn=664
- opencode-tool: n=26765 fp=54 fn=5069
- opencode-user: n=1466 fp=0 fn=109
- orch-brief: n=722 fp=0 fn=186
- orch-bus: n=236 fp=0 fn=51
- orch-task: n=49 fp=0 fn=17
- public-nl2bash: n=6927 fp=8 fn=1432
- public-squad: n=37475 fp=0 fn=37115
- public-tldr: n=20894 fp=258 fn=0
- synthetic: n=14 fp=0 fn=4
- system-docs: n=869 fp=14 fn=0
- voice: n=221 fp=0 fn=23

## By router path

- known-cmd:alias: n=25 err=0
- known-cmd:ansible: n=16 err=0
- known-cmd:apt: n=16 err=0
- known-cmd:awk: n=22 err=0
- known-cmd:bg: n=6 err=0
- known-cmd:brew: n=45 err=0
- known-cmd:cargo: n=196 err=0
- known-cmd:cat: n=610 err=0
- known-cmd:cd: n=6773 err=0
- known-cmd:chmod: n=102 err=0
- known-cmd:chown: n=51 err=0
- known-cmd:claude: n=13 err=0
- known-cmd:cmake: n=30 err=0
- known-cmd:code: n=21 err=0
- known-cmd:conda: n=98 err=0
- known-cmd:cp: n=31 err=0
- known-cmd:curl: n=106 err=0
- known-cmd:df: n=3 err=0
- known-cmd:dmesg: n=2 err=0
- known-cmd:dnf: n=59 err=0
- known-cmd:docker: n=422 err=0
- known-cmd:du: n=22 err=0
- known-cmd:echo: n=336 err=0
- known-cmd:env: n=25 err=0
- known-cmd:export: n=87 err=0
- known-cmd:false: n=2 err=0
- known-cmd:fc: n=2 err=0
- known-cmd:fd: n=73 err=0
- known-cmd:ffmpeg: n=32 err=1
- known-cmd:ffprobe: n=9 err=0
- known-cmd:fg: n=3 err=0
- known-cmd:find: n=2443 err=295
- known-cmd:gcc: n=7 err=0
- known-cmd:gh: n=372 err=0
- known-cmd:git: n=1280 err=1
- known-cmd:glab: n=58 err=0
- known-cmd:go: n=53 err=0
- known-cmd:grep: n=579 err=4
- known-cmd:head: n=45 err=0
- known-cmd:history: n=14 err=0
- known-cmd:hostname: n=11 err=0
- known-cmd:htop: n=5 err=0
- known-cmd:jobs: n=18 err=0
- known-cmd:journalctl: n=18 err=0
- known-cmd:jq: n=6 err=0
- known-cmd:just: n=17 err=0
- known-cmd:kill: n=56 err=8
- known-cmd:kubectl: n=173 err=0
- known-cmd:less: n=2 err=0
- known-cmd:ls: n=185 err=0
- known-cmd:make: n=65 err=3
- known-cmd:mamba: n=13 err=0
- known-cmd:mkdir: n=153 err=0
- known-cmd:more: n=3 err=0
- known-cmd:mount: n=23 err=0
- known-cmd:mv: n=59 err=0
- known-cmd:mysql: n=11 err=0
- known-cmd:node: n=7 err=0
- known-cmd:npm: n=182 err=0
- known-cmd:nvim: n=6 err=0
- known-cmd:pip: n=74 err=0
- known-cmd:podman: n=113 err=0
- known-cmd:printf: n=25 err=0
- known-cmd:ps: n=34 err=0
- known-cmd:psql: n=19 err=0
- known-cmd:pwd: n=8 err=0
- known-cmd:python: n=75 err=0
- known-cmd:python3: n=418 err=0
- known-cmd:redis-cli: n=20 err=0
- known-cmd:rg: n=177 err=0
- known-cmd:rm: n=81 err=0
- known-cmd:rmdir: n=9 err=0
- known-cmd:rsync: n=121 err=0
- known-cmd:rustc: n=40 err=0
- known-cmd:scp: n=21 err=0
- known-cmd:sed: n=522 err=0
- known-cmd:source: n=22 err=0
- known-cmd:sqlite3: n=7 err=0
- known-cmd:ssh: n=166 err=0
- known-cmd:stow: n=2 err=0
- known-cmd:sudo: n=1401 err=0
- known-cmd:systemctl: n=130 err=0
- known-cmd:tail: n=45 err=0
- known-cmd:tar: n=31 err=0
- known-cmd:task: n=1 err=0
- known-cmd:test: n=30 err=0
- known-cmd:tmux: n=79 err=0
- known-cmd:top: n=61 err=0
- known-cmd:touch: n=45 err=0
- known-cmd:trap: n=3 err=0
- known-cmd:true: n=2 err=0
- known-cmd:unalias: n=7 err=0
- known-cmd:unzip: n=9 err=0
- known-cmd:vim: n=23 err=0
- known-cmd:wget: n=15 err=0
- known-cmd:whoami: n=2 err=0
- known-cmd:yq: n=13 err=0
- known-cmd:yum: n=35 err=0
- known-cmd:zip: n=35 err=0
- nb: n=24786 err=6660
- nl-hint: n=376 err=0
- shell-shape: n=75764 err=38038
- sigil-!: n=24 err=0
- sigil-?: n=27 err=0

## Worst sessions (>=5 lines)

- public-squad::squad:Ottoman_Empire: err=554/554
- public-squad::squad:Adult_contemporary_music: err=341/341
- public-squad::squad:Buckingham_Palace: err=646/646
- public-squad::squad:Empiricism: err=383/383
- public-squad::squad:Mary_(mother_of_Jesus): err=578/578
- public-squad::squad:Royal_Institute_of_British_Architects: err=392/392
- public-squad::squad:John_Kerry: err=416/416
- public-squad::squad:Great_power: err=307/307
- public-squad::squad:Comprehensive_school: err=315/315
- public-squad::squad:BeiDou_Navigation_Satellite_System: err=499/499

## Top false positives (command routed to agent — the expensive error)

- conf=1.0 via=nb [opencode-assistant] Yes — that's exactly how the alert loop works, and the Plivo crossing (their balance is $3.74, below the line) fired rig
- conf=1.0 via=nb [system-docs] complex.  ie SunProC doesn't understand -fPIC for library building.  Irix
- conf=1.0 via=nb [opencode-tool] \item Undertook the calculation of electron-molecule collision cross-sections for various elemental gases under the guid
- conf=1.0 via=nb [public-tldr] wifivelocityd
- conf=1.0 via=nb [opencode-tool] entire plan is the optional step-4 tiny-LM training sweep (a few dollars of$
- conf=1.0 via=nb [public-tldr] tuned-adm recommend
- conf=1.0 via=nb [opencode-tool] An AI productivity platform for knowledge workers, acquired after raising \$100k+ across two rounds.
- conf=1.0 via=nb [public-tldr] cradle elastic populate
- conf=1.0 via=nb [public-tldr] terminator
- conf=1.0 via=nb [opencode-tool] case "$GRAPHIC_DRIVER" in
- conf=1.0 via=nb [system-docs] Code of Conduct
- conf=1.0 via=nb [opencode-tool] There are only 2 commands you'll need: \datedsubsection and \datedsubsectionnarrow. Their arguments are the same, they j
- conf=1.0 via=nb [opencode-tool] \item Led all technical vision and execution across multiple product iterations — from a task-to-calendar blocking syste
- conf=1.0 via=nb [opencode-assistant] Found it — a third escaping layer bug: the Read-selector's \" unescapes to a bare " inside the eval'd source's own quote
- conf=1.0 via=nb [opencode-tool] 38: touch "$lock"   # the listener ignores the mic while this exists
- conf=1.0 via=nb [opencode-tool] \item Designed Signals, a provider-neutral event substrate --- adapters forward normalized events, deterministic filters
- conf=1.0 via=nb [opencode-tool] 2 commands, 2 thoughts, 1 tool                                                      Hy4 flash Free$
- conf=1.0 via=nb [opencode-tool] \item Designed what was likely one of the first delegation-based multi-agent architectures in production, before agentic
- conf=1.0 via=nb [public-nl2bash] which find
- conf=1.0 via=nb [system-docs] However, both required -lsocket on the link line of the Makefile or you

## Top false negatives (query sent to shell)

- conf=1.0 via=nb [orch-brief] Cash on Delivery — prod end-to-end runbook (PR #487, deployed 6ef715c4)
- conf=1.0 via=nb [opencode-tool] ===verify api syntax (read-only list)===
- conf=1.0 via=nb [opencode-assistant] Gig side = bookings on shifts, with opsApprovedBy explicitly distinguishing ops involvement — strong signal. For the ful
- conf=1.0 via=nb [opencode-tool] mAGI is an agent-first desktop built on Fedora and Hyprland: one orchestrator agent in tmux runs the desktop with worker
- conf=1.0 via=nb [opencode-tool] 1045: # server row (sqlite session_v2) appears only on the first accepted message — so a
- conf=1.0 via=nb [opencode-tool] 61:                         cmd = inp.get('command') or inp.get('cmd') or ''
- conf=1.0 via=nb [opencode-tool] B1 — prompt delivery logging (X-length)
- conf=1.0 via=nb [opencode-tool] 43596: timestamp=2026-11-27T11:35:27.775Z level=INFO run=b85cce87 message="update check" current=2.4.2 latest=2.4.2 role
- conf=1.0 via=nb [opencode-tool] summ = data.get("summary", "")
- conf=1.0 via=nb [orch-bus] Business 8287754378 · pg · Reached on a Jyoti COLD_INTAKE call 2026-11-15: a business, not a worker. Sudhir (only a firs
- conf=1.0 via=nb [opencode-tool] orch spawn resume-update: started OK (time.updated advanced)
- conf=1.0 via=nb [opencode-tool] === any invalid_request anywhere in session_message today ===
- conf=1.0 via=nb [opencode-tool] usage: voice-digest-run FROM TO   (ISO times, e.g. 2026-11-14T15:00+05:30)
- conf=1.0 via=nb [opencode-tool] 43812: timestamp=2026-11-27T15:35:33.811Z level=INFO run=df7db0dc message="update check done" action=up-to-date role=cli
- conf=1.0 via=nb [orch-bus] SWITCH ZEPTO · 5:07 pm Sanya: Ok
- conf=1.0 via=nb [opencode-assistant] calls answered, all systems     0   y   2      ▼ -2   30m    0
- conf=1.0 via=nb [opencode-tool] Build · DeepSeek V4.1 Flash Free · 397ms
- conf=1.0 via=nb [opencode-tool] 5: - Eval files: data/agent_commands.jsonl, data/voice_queries.jsonl, data/hard_cases.jsonl
- conf=1.0 via=nb [opencode-tool] 25383 11-27 09:29 user 09:27 trie-magi-eva: v3 NERV command-center reskin pushed as magi/add-magi-page-v3 (a770e6c): pur
- conf=1.0 via=nb [opencode-tool] agent magi-promo finished a turn: · Whisking… (running Stop hooks… 0/3 · 10s · ↓ 17 tokens) ⏵⏵ bypass permissions on · g

## Adversarial hard-case errors (all, deduped)

- true=command pred=query conf=0.887 via=nb hint=never [cmd-looks-like-query] man find

## Lowest-confidence lines (confirm-candidates)

- conf=0.501 ERR true=query pred=command via=nb drwxr-xr-x. 1 pankajgarkoti pankajgarkoti   0 Nov 28 20:39 config
- conf=0.501 OK true=query pred=query via=nb total 6. 14d referrers (unique
- conf=0.502 OK true=query pred=query via=nb Kishore Kantilal Jain 9075050981 (Sector 48, said yes to a cook job on 1 Nov)
- conf=0.502 ERR true=query pred=command via=nb 575:         self.wifi_name = ssid.into();
- conf=0.502 ERR true=query pred=command via=nb 578:         self.wifi_name = ssid.into();
- conf=0.502 ERR true=query pred=command via=nb weak_ptr_factory_.GetWeakPtr(), key));
- conf=0.503 ERR true=query pred=command via=nb Triggers: ● voice-health.service
- conf=0.503 ERR true=query pred=command via=nb if sid in running:
- conf=0.503 ERR true=query pred=command via=nb in the same notes repo
- conf=0.503 ERR true=query pred=command via=nb note's "## Open threads" checklist: tick a box there to close it
- conf=0.503 ERR true=query pred=command via=nb Bus 001 Device 011: ID 303a:1001 Espressif USB JTAG/serial debug unit
- conf=0.504 ERR true=query pred=command via=nb 32:         let mut bytes = Vec::new();
- conf=0.504 ERR true=query pred=command via=nb Append all PNG and JPG files to tar archive 'images.tar'
- conf=0.505 OK true=query pred=query via=nb website-revamp: muse-spark-1.3-contributor in: 65864 out: 2227
- conf=0.505 OK true=query pred=query via=nb website-revamp: muse-spark-1.3-contributor in: 32655 out: 2011
- conf=0.506 OK true=query pred=query via=nb decisions     the owner's decisions, so nothing is re-asked or re-litigated
- conf=0.506 OK true=query pred=query via=nb 5 ash-questions nvim dead=0
- conf=0.506 OK true=query pred=query via=nb 4 ash-questions nvim dead=0
- conf=0.507 ERR true=query pred=command via=nb binds               → Lists all registered binds
- conf=0.507 ERR true=command pred=query via=nb vagrant reload

