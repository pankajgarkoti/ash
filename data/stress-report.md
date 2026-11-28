# ash stress report (agent-driven campaign, local simulation)

- Simulated: 24.0h x 5000.0/h = 120000.0 lines (seed 7); wall-clock 11.6s. Corpus cycles deterministically.
- Train: data/gold_labels.jsonl, data/agent_commands.jsonl, data/voice_queries.jsonl, data/hard_cases.jsonl, data/system_docs.jsonl, data/public_commands.jsonl (102231 lines, command/query only). Eval = session/source-disjoint 20% holdout (25557 lines, 3818 sessions): no leakage.
- Eval files: data/gold_labels.jsonl, data/agent_commands.jsonl, data/voice_queries.jsonl, data/hard_cases.jsonl
- Router: rules + Naive-Bayes (data/gold_labels.jsonl, data/agent_commands.jsonl, data/voice_queries.jsonl, data/hard_cases.jsonl, data/system_docs.jsonl, data/public_commands.jsonl vocab 58561, model 3978467 bytes).

## Headline (binary command/query lines)

- n=119846 (+96 mixed tracked separately)
- accuracy=0.9954 fp=435 (rate 0.0036) fn=114 (rate 0.5253)
- FP budget: <0.5% command->query. PASS.
- mixed->query: 76/96 (mixed should mostly stay shell at L1)

## Calibration (confidence vs accuracy)

- low<0.6: n=78 acc=0.3974
- mid0.6-0.8: n=319 acc=0.6395
- high0.8-0.95: n=436 acc=0.7156
- vhigh>=0.95: n=119013 acc=0.9978

## By source

- adversarial: n=339 fp=0 fn=0
- agent-claude: n=33857 fp=0 fn=0
- agent-opencode: n=2148 fp=0 fn=0
- opencode-user: n=49 fp=0 fn=35
- orch-brief: n=57 fp=0 fn=57
- public-nl2bash: n=17880 fp=5 fn=0
- public-tldr: n=63411 fp=421 fn=0
- system-docs: n=1994 fp=9 fn=0
- voice: n=111 fp=0 fn=22

## By router path

- known-cmd:alias: n=86 err=0
- known-cmd:ansible: n=102 err=0
- known-cmd:apt: n=78 err=0
- known-cmd:awk: n=116 err=0
- known-cmd:bg: n=9 err=0
- known-cmd:brew: n=151 err=0
- known-cmd:cargo: n=449 err=0
- known-cmd:cat: n=1822 err=0
- known-cmd:cd: n=18846 err=0
- known-cmd:chmod: n=153 err=0
- known-cmd:chown: n=333 err=0
- known-cmd:claude: n=14 err=0
- known-cmd:cmake: n=149 err=0
- known-cmd:code: n=33 err=0
- known-cmd:conda: n=240 err=0
- known-cmd:cp: n=86 err=0
- known-cmd:curl: n=311 err=0
- known-cmd:df: n=34 err=0
- known-cmd:dmesg: n=4 err=0
- known-cmd:dnf: n=175 err=0
- known-cmd:docker: n=1284 err=0
- known-cmd:du: n=132 err=0
- known-cmd:echo: n=804 err=0
- known-cmd:env: n=71 err=0
- known-cmd:export: n=204 err=0
- known-cmd:false: n=14 err=0
- known-cmd:fc: n=4 err=0
- known-cmd:fd: n=10 err=0
- known-cmd:ffmpeg: n=46 err=0
- known-cmd:ffprobe: n=49 err=0
- known-cmd:fg: n=15 err=0
- known-cmd:find: n=11104 err=0
- known-cmd:gcc: n=167 err=0
- known-cmd:gh: n=1289 err=0
- known-cmd:git: n=3742 err=0
- known-cmd:glab: n=110 err=0
- known-cmd:go: n=191 err=0
- known-cmd:grep: n=2232 err=0
- known-cmd:head: n=78 err=0
- known-cmd:history: n=72 err=0
- known-cmd:hostname: n=4 err=0
- known-cmd:htop: n=10 err=0
- known-cmd:jobs: n=13 err=0
- known-cmd:journalctl: n=85 err=0
- known-cmd:jq: n=15 err=0
- known-cmd:just: n=16 err=0
- known-cmd:kill: n=124 err=0
- known-cmd:kubectl: n=449 err=0
- known-cmd:less: n=18 err=0
- known-cmd:ls: n=533 err=0
- known-cmd:make: n=75 err=0
- known-cmd:mamba: n=10 err=0
- known-cmd:mkdir: n=436 err=0
- known-cmd:more: n=18 err=0
- known-cmd:mount: n=228 err=0
- known-cmd:mv: n=193 err=0
- known-cmd:mysql: n=122 err=0
- known-cmd:nano: n=30 err=0
- known-cmd:node: n=9 err=0
- known-cmd:npm: n=656 err=0
- known-cmd:nvim: n=9 err=0
- known-cmd:pip: n=259 err=0
- known-cmd:pipx: n=14 err=0
- known-cmd:podman: n=252 err=0
- known-cmd:printf: n=123 err=0
- known-cmd:ps: n=161 err=0
- known-cmd:psql: n=104 err=0
- known-cmd:pwd: n=24 err=0
- known-cmd:python: n=166 err=0
- known-cmd:python3: n=1248 err=0
- known-cmd:redis-cli: n=32 err=0
- known-cmd:rg: n=472 err=0
- known-cmd:rm: n=197 err=0
- known-cmd:rmdir: n=55 err=0
- known-cmd:rsync: n=430 err=0
- known-cmd:rustc: n=28 err=0
- known-cmd:scp: n=86 err=0
- known-cmd:sed: n=1900 err=0
- known-cmd:source: n=36 err=0
- known-cmd:sqlite3: n=5 err=0
- known-cmd:ssh: n=685 err=0
- known-cmd:stow: n=34 err=0
- known-cmd:sudo: n=4132 err=0
- known-cmd:systemctl: n=409 err=0
- known-cmd:tail: n=262 err=0
- known-cmd:tar: n=197 err=0
- known-cmd:terraform: n=150 err=0
- known-cmd:test: n=31 err=0
- known-cmd:tmux: n=254 err=0
- known-cmd:top: n=249 err=0
- known-cmd:touch: n=143 err=0
- known-cmd:trap: n=23 err=0
- known-cmd:true: n=19 err=0
- known-cmd:unalias: n=13 err=0
- known-cmd:unzip: n=56 err=0
- known-cmd:vim: n=23 err=0
- known-cmd:wget: n=61 err=0
- known-cmd:whoami: n=30 err=0
- known-cmd:yum: n=96 err=0
- known-cmd:zip: n=38 err=0
- nb: n=4486 err=535
- nl-hint: n=14 err=0
- shell-shape: n=55062 err=14
- sigil-!: n=79 err=0

## Worst sessions (>=5 lines)

- public-tldr::tldr:ko/common/speedcrunch.md: err=5/5
- orch-brief::brief:2026-11-15/call-watch.md: err=9/9
- orch-brief::brief:2026-11-15/magi-release.md: err=5/5
- orch-brief::brief:2026-11-16/cod-screens.md: err=5/5
- public-tldr::tldr:es/common/gdmsetup.md: err=5/5
- public-tldr::tldr:ar/common/lzdiff.md: err=5/5
- opencode-user::ses_de0a69c16ffeoZ22BGu5TUQP4y: err=5/5
- public-tldr::tldr:linux/pirut.md: err=5/5
- public-tldr::tldr:ko/osx/drutil.md: err=9/9
- orch-brief::brief:2026-11-16/ledger-anchors-OWNER-STEPS.md: err=20/20

## Top false positives (command routed to agent — the expensive error)

- conf=1.0 via=nb [public-tldr] urxvt
- conf=1.0 via=nb [public-tldr] Get-WUHistory -MaxDate (Get-Date).AddDays(-1)
- conf=1.0 via=nb [public-tldr] wg genpsk
- conf=1.0 via=nb [public-tldr] cowsay "Hello world"
- conf=1.0 via=nb [public-tldr] deallocvt
- conf=0.999 via=nb [public-tldr] SafeEjectGPU gpus
- conf=0.999 via=nb [public-tldr] kcadm.sh get realms
- conf=0.999 via=nb [public-tldr] buzzphrase
- conf=0.999 via=nb [public-tldr] bazel clean
- conf=0.997 via=nb [public-tldr] phpize
- conf=0.996 via=nb [public-tldr] drutil burn -noverify -eject -iso9660
- conf=0.996 via=nb [public-tldr] virtualenvwrapper
- conf=0.993 via=nb [public-tldr] phpdox
- conf=0.99 via=nb [public-tldr] sbctl sign-all
- conf=0.989 via=nb [public-tldr] Get-WUHistory
- conf=0.988 via=nb [public-tldr] bazel help
- conf=0.987 via=nb [public-tldr] bazel info
- conf=0.987 via=nb [public-tldr] steam -tenfoot
- conf=0.982 via=nb [public-tldr] Get-WUHistory -Last 10
- conf=0.982 via=nb [public-tldr] lsvirtualenv

## Top false negatives (query sent to shell)

- conf=1.0 via=nb [orch-brief] problems: calls to people NOT picked by post call processing, calls on non-prepaid posts, repeat dials of the same perso
- conf=1.0 via=nb [orch-brief] MAGI: add the event bus + browser-to-bus as DEFAULT components, generalised:
- conf=1.0 via=nb [orch-brief] You built Cash on Delivery (#487-#490, docs/cod/ASSUMPTIONS.md). COD is LIVE now: COD_MODE=on, 50%, and as of 11:08 the 
- conf=1.0 via=nb [orch-brief] If booked, resolve his two complaints today in complaints_v2 (status RESOLVED, resolution "Booked on Vikalp Housekeeping
- conf=1.0 via=nb [opencode-user] Bring back the orchestrator in the second tmux window.
- conf=1.0 via=nb [orch-brief] READ-ONLY investigation. Report the answer plainly.
- conf=1.0 via=nb [orch-brief] Say "repo created" and the orchestrator pushes the seed.
- conf=1.0 via=nb [orch-brief] calls placed since last check: count by purpose/post, connected vs not, durations, decisions (GO/MAYBE/NO/...), who was 
- conf=1.0 via=nb [opencode-user] Everything else in your existing brief stays: headline-by-default, detail behind HUD_NUMBERS_DETAIL, in-place redraw, re
- conf=1.0 via=nb [opencode-user] Status check: reply with one bus line stating what you are working on right now and what finishes next. If idle with not
- conf=1.0 via=nb [orch-brief] Make 3 NEW directions, each genuinely good and distinct — think of the craft level of good open-source/dev-tool identiti
- conf=1.0 via=nb [opencode-user] Tests are green 19/19 — run orch done hmi-tests with the one-line result so the row closes.
- conf=1.0 via=nb [opencode-user] Policy update (owner order): you are fully browser-autonomous. OTPs, email verifications, logins — do them yourself in t
- conf=1.0 via=nb [voice] all it knows that value is...
- conf=1.0 via=nb [orch-brief] The red chip "COD-capable workers (app ≥ 41): 0 — every COD post falls back to classic" means COD is effectively OFF rig
- conf=1.0 via=nb [opencode-user] SOP update: if you ever refuse-or-stall on safety grounds, I will spin a narrow session on another model to clear that e
- conf=1.0 via=nb [orch-brief] Create the repo as a Switchlocally org owner:
- conf=1.0 via=nb [orch-brief] Name: ledger-anchors. PRIVATE (owner, 16 Nov 16:40). Leave it empty (no README, .gitignore or license).
- conf=1.0 via=nb [opencode-user] You are the numbers agent on the Switch repo (read-only prod DB). Task: the owner asked for "the numbers for the previou
- conf=0.999 via=nb [orch-brief] Put the token in Vercel without it touching disk. Pick one:

## Adversarial hard-case errors (all, deduped)

- none

## Lowest-confidence lines (confirm-candidates)

- conf=0.501 ERR true=command pred=query via=nb pipwin list
- conf=0.519 ERR true=command pred=query via=nb packtpub whoami
- conf=0.522 ERR true=command pred=query via=nb clifm
- conf=0.551 ERR true=command pred=query via=nb zotero
- conf=0.551 OK true=command pred=command via=nb fastlane run clean_cocoapods_cache
- conf=0.554 ERR true=command pred=query via=nb gdmsetup
- conf=0.558 OK true=command pred=command via=nb kmutil find
- conf=0.559 ERR true=command pred=query via=nb sntpd
- conf=0.564 OK true=command pred=command via=nb mpc next
- conf=0.565 OK true=command pred=command via=nb dbeaver
- conf=0.57 OK true=command pred=command via=nb laydown clear
- conf=0.574 OK true=command pred=command via=nb fuck
- conf=0.577 ERR true=command pred=query via=nb nsnake
- conf=0.58 ERR true=command pred=query via=nb mpc stop
- conf=0.584 ERR true=command pred=query via=nb tye push
- conf=0.59 ERR true=command pred=query via=nb tye build
- conf=0.593 OK true=command pred=command via=nb duc info
- conf=0.6 ERR true=command pred=query via=nb speedcrunch
- conf=0.602 OK true=command pred=command via=nb mole optimize
- conf=0.603 ERR true=command pred=query via=nb hangman

