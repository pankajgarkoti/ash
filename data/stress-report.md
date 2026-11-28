# ash stress report (agent-driven campaign, local simulation)

- Simulated: 24.0h x 5000.0/h = 120000.0 lines (seed 7); wall-clock 4.5s. Corpus cycles deterministically.
- Train: data/synthetic_seed.jsonl (60 lines, command/query only). Eval sources are disjoint: no leakage.
- Eval files: data/agent_commands.jsonl, data/voice_queries.jsonl, data/hard_cases.jsonl
- Router: rules + Naive-Bayes (data/synthetic_seed.jsonl vocab 573, model 34110 bytes).

## Headline (binary command/query lines)

- n=106894 (+36 mixed tracked separately)
- accuracy=0.993 fp=5 (rate 0.0) fn=746 (rate 0.4654)
- FP budget: <0.5% command->query. PASS.
- mixed->query: 10/36 (mixed should mostly stay shell at L1)

## Calibration (confidence vs accuracy)

- low<0.6: n=135 acc=0.4815
- mid0.6-0.8: n=252 acc=0.4405
- high0.8-0.95: n=426 acc=0.7019
- vhigh>=0.95: n=106081 acc=0.9961

## By source

- adversarial: n=301 fp=0 fn=14
- agent-claude: n=98565 fp=5 fn=0
- agent-opencode: n=6526 fp=0 fn=0
- voice: n=1502 fp=0 fn=732

## By router path

- known-cmd:awk: n=85 err=0
- known-cmd:brew: n=2 err=0
- known-cmd:cargo: n=24 err=0
- known-cmd:cat: n=3431 err=0
- known-cmd:cd: n=54897 err=0
- known-cmd:chmod: n=47 err=0
- known-cmd:claude: n=34 err=0
- known-cmd:cp: n=163 err=0
- known-cmd:curl: n=350 err=0
- known-cmd:df: n=15 err=0
- known-cmd:dmesg: n=6 err=0
- known-cmd:docker: n=186 err=0
- known-cmd:du: n=9 err=0
- known-cmd:echo: n=645 err=0
- known-cmd:env: n=27 err=0
- known-cmd:export: n=828 err=0
- known-cmd:false: n=2 err=0
- known-cmd:ffmpeg: n=21 err=0
- known-cmd:ffprobe: n=5 err=0
- known-cmd:find: n=109 err=3
- known-cmd:gh: n=1284 err=0
- known-cmd:git: n=2951 err=0
- known-cmd:go: n=13 err=0
- known-cmd:grep: n=5121 err=0
- known-cmd:head: n=120 err=0
- known-cmd:history: n=2 err=0
- known-cmd:jobs: n=3 err=0
- known-cmd:journalctl: n=74 err=0
- known-cmd:jq: n=22 err=0
- known-cmd:just: n=6 err=3
- known-cmd:kill: n=53 err=0
- known-cmd:kubectl: n=2 err=0
- known-cmd:ls: n=1300 err=0
- known-cmd:make: n=2 err=2
- known-cmd:mkdir: n=577 err=0
- known-cmd:mv: n=18 err=0
- known-cmd:node: n=139 err=0
- known-cmd:npm: n=46 err=0
- known-cmd:pip: n=5 err=0
- known-cmd:podman: n=171 err=0
- known-cmd:printf: n=15 err=0
- known-cmd:ps: n=90 err=0
- known-cmd:psql: n=116 err=0
- known-cmd:pwd: n=11 err=0
- known-cmd:python: n=3 err=0
- known-cmd:python3: n=2974 err=0
- known-cmd:rg: n=1118 err=0
- known-cmd:rm: n=193 err=0
- known-cmd:rsync: n=5 err=0
- known-cmd:scp: n=3 err=0
- known-cmd:sed: n=4821 err=0
- known-cmd:sqlite3: n=167 err=0
- known-cmd:ssh: n=212 err=0
- known-cmd:stow: n=5 err=0
- known-cmd:sudo: n=23 err=0
- known-cmd:systemctl: n=129 err=0
- known-cmd:tail: n=392 err=0
- known-cmd:tar: n=3 err=0
- known-cmd:test: n=4 err=0
- known-cmd:tmux: n=1213 err=0
- known-cmd:top: n=5 err=0
- known-cmd:touch: n=5 err=0
- known-cmd:true: n=5 err=0
- known-cmd:whoami: n=2 err=0
- nb: n=14533 err=586
- nl-hint: n=77 err=0
- shell-shape: n=21063 err=157
- sigil-!: n=8 err=0
- sigil-?: n=10 err=0

## Worst sessions (>=5 lines)

- voice::2026-11-15.jsonl: err=23/33
- voice::2026-11-16.jsonl: err=18/27
- voice::2026-11-27.jsonl: err=148/257
- voice::2026-11-24.jsonl: err=106/198
- voice::2026-11-17.jsonl: err=23/44
- voice::2026-11-18.jsonl: err=5/10
- voice::2026-11-21.jsonl: err=163/335
- voice::2026-11-23.jsonl: err=31/64
- voice::2026-11-14.jsonl: err=62/131
- adversarial::destructive-nl: err=5/11

## Top false positives (command routed to agent — the expensive error)

- conf=0.721 via=nb [agent-claude] orch-bus emit magi-release "QA addendum: full byte compare of the two ISOs finished: 4,134,298,686 of 5,420,548,096 byte
- conf=0.654 via=nb [agent-claude] date

## Top false negatives (query sent to shell)

- conf=1.0 via=nb [voice] So you're mental, always even yourself.
- conf=1.0 via=nb [voice] We are getting hurt on durability test 2 coming up, Corvette C8006 durability test 2, and we also have what else we have
- conf=1.0 via=nb [voice] He unlocked your memories, yes.
- conf=1.0 via=nb [voice] A second, detailed three-dimensional model of features.
- conf=1.0 via=nb [voice] From disdain to despair, four seconds flack.
- conf=1.0 via=nb [voice] All the roof was yellow originally, or as we got back window.
- conf=1.0 via=nb [voice] Yeah, but, so it's almost November and it feels like a hundred degrees.
- conf=1.0 via=nb [voice] and because Java has decoded base 64 from total strangers on their walk, and Kaleef says they got remote code execution 
- conf=1.0 via=nb [voice] They're now going to be very installed on your hardware.
- conf=1.0 via=nb [voice] We'll break down how each attack actually works, but find out why hacking 178 major websites only paid out
- conf=1.0 via=nb [voice] She looks like her name is Cupcake. Well, look, this dog is not going to fight anybody. You might be dealing with medica
- conf=1.0 via=nb [voice] but basically we will see another one. We will see you again.
- conf=1.0 via=nb [voice] We're putting a data center in here actually. As you can see, we've sustained a stream damage, so our mechanic Nick is g
- conf=1.0 via=nb [voice] So we have a flocked air really test.
- conf=1.0 via=nb [voice] Christian Von Koenigsegg himself has said so So we're gonna be putting that to the test When I started this YouTube chan
- conf=1.0 via=nb [voice] He says no, he's not a refrigerator. He's no, not a refrigerator. I'm saying it's dripping. That's condensation from the
- conf=1.0 via=nb [voice] While those are offline, we've been using the downtime to redesign the entire app with paper, the sponsor of today's vid
- conf=1.0 via=nb [voice] Okay, we're access to our popular services.
- conf=1.0 via=nb [voice] I just want to really make fun, but he's really fun.
- conf=1.0 via=nb [voice] Maybe he's out with a color dispute.

## Adversarial hard-case errors (all, deduped)

- true=query pred=command conf=1.0 via=nb hint=L1+confirm [destructive-nl] remove all stopped containers
- true=query pred=command conf=0.999 via=nb hint=L1 [query-looks-like-cmd] is the backup service still running
- true=query pred=command conf=0.999 via=nb hint=L1+confirm [destructive-nl] uninstall the old kernel packages
- true=query pred=command conf=0.99 via=known-cmd:find hint=L1 [query-looks-like-cmd] find files modified yesterday
- true=query pred=command conf=0.928 via=nb hint=L1 [query-looks-like-cmd] search my notes for the word invoice

## Lowest-confidence lines (confirm-candidates)

- conf=0.502 OK true=query pred=query via=nb We're pushing to here and we're pushing to here.
- conf=0.506 ERR true=query pred=command via=nb Create a new note for today.
- conf=0.506 ERR true=query pred=command via=nb No one knows what must the noise adjust Don't jeez let me hold them up
- conf=0.506 ERR true=query pred=command via=nb Also, do that in traffic I would do a floor trip.
- conf=0.506 ERR true=query pred=command via=nb Here we go.
- conf=0.508 OK true=query pred=query via=nb did the nightly backup succeed
- conf=0.511 ERR true=query pred=command via=nb program to represent, reflect, and self-doubt, but you all are going so remarkably.
- conf=0.516 ERR true=query pred=command via=nb I'll tell you what's-
- conf=0.516 ERR true=query pred=command via=nb It allows you to slice up, say, and beat 4 CPU.
- conf=0.517 OK true=query pred=query via=nb I'm really going to touch the brain this time.
- conf=0.519 ERR true=query pred=command via=nb I'm not an investigator, I am a country!
- conf=0.523 OK true=query pred=query via=nb and the human race has been an incurable disease that doesn't even have the kindness to kill you.
- conf=0.523 OK true=query pred=query via=nb and it's a tragedy for anybody.
- conf=0.53 OK true=query pred=query via=nb You must be here to watch!
- conf=0.53 OK true=query pred=query via=nb This ain't really for ya, this is for the lawyer, man, so ya
- conf=0.531 OK true=query pred=query via=nb to feel us and not save lives.
- conf=0.533 OK true=command pred=command via=nb help git-push
- conf=0.537 OK true=query pred=query via=nb 200 human slams, and 19 four-wheeler slams, that was actually very impressive, I was very impressed with that. Let's see
- conf=0.539 OK true=query pred=query via=nb Hold it so bad.
- conf=0.539 OK true=query pred=query via=nb No matter how you slice it.

