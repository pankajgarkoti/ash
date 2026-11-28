# gold-dp-b review: blind second labelling pass, shard b (in-b, 888 lines)

Independent blind pass. Read LABELING.md only. Did not read data/gold_labels.jsonl or any gold-*-review.md.
Input: data/gold-dp-in-b.jsonl (888 lines). Output: data/gold-dp-b.jsonl (annotator=gold-dp-b).

## Counts

Total 888: command 46, query 43, mixed 85, out_of_scope 2, excluded 712.

| source | n | command | query | mixed | out_of_scope | excluded |
|---|---|---|---|---|---|---|
| adversarial | 21 | 14 | 4 | 3 | 0 | 0 |
| agent-opencode | 32 | 32 | 0 | 0 | 0 | 0 |
| opencode-assistant | 187 | 0 | 0 | 0 | 2 | 185 |
| opencode-user | 74 | 0 | 34 | 26 | 0 | 14 |
| orch-brief | 22 | 0 | 0 | 0 | 0 | 22 |
| orch-bus | 107 | 0 | 0 | 0 | 0 | 107 |
| public-shakespeare | 273 | 0 | 0 | 0 | 0 | 273 |
| voice | 172 | 0 | 5 | 56 | 0 | 111 |

## Policy (own judgment, LABELING.md-faithful)

- query = line a human could plausibly type at the shell prompt intending the agent (imperative instructions, questions, bug/problem reports to the agent).
- command = line that would run in shell as-is (known command first, pipes/redirects/&&/flags/~/paths/assignments). Shell shape assessed on the line itself, not on command names mentioned inside NL prose.
- mixed = terse fragments, vague observations, conversational filler; per LABELING.md rule 6, doubt resolves to mixed (router stays on fast path).
- excluded = not user-typed input: all public-shakespeare (stage dialogue), opencode-assistant (assistant narration), orch-bus (status/log/progress/third-party WA text), orch-brief (brief doc prose); plus pasted log/status lines and media narration/lyrics/dialogue in user/voice sources.
- out_of_scope = non-English-dominant lines (2 opencode-assistant lines: one Chinese-dominant, one bilingual timetable row). Romanized-Hindi bus text stays excluded (Latin script, log source). The opencode-user line quoting a Hindi UI string stays query (English-dominant instruction).
- voice: video/game/song narration and third-party declaratives -> excluded; agent-plausible imperatives/questions and problem reports -> query; everything else -> mixed. Adversarial which-process/tell-me/show-me/help-me NL lines -> query even though they start with command-looking words (cf LABELING.md ex.6: find files modified yesterday -> query).

## Uncertainty queue (67 lines: human decides, unresolved)

| # | source | prov. label | why human should decide | text (trunc 140) |
|---|---|---|---|---|
| 1 | opencode-user | mixed | single-token fragment | yo |
| 2 | opencode-user | query | English instruction; contains Hindi UI string quoted | Review the uncommitted diff (git -C ... diff; read lib/partner-app-job.ts and its test). Check it fulfils the semantics above for BOTH hi an |
| 3 | opencode-user | mixed | terse noun phrase, no verb | Google Chrome developer tooling. |
| 4 | opencode-user | mixed | conversational filler, unclear intent | Yeah, go to me. Thank you for that. I'm doing something. Yeah, go to me. |
| 5 | opencode-user | mixed | fragment, unclear referent | It got it. I mean Joe. |
| 6 | opencode-user | mixed | declarative status, no clear request | This is still a call mode quality level. |
| 7 | opencode-user | query | imperative; push = NL here, not git subcommand | push the agents thing too. btw. |
| 8 | opencode-user | mixed | declarative fragment | there are already tabs in there |
| 9 | opencode-user | excluded | looks like git status output pasted, not a prompt | M agent/lib/reflex/runner.py |
| 10 | opencode-user | excluded | status-like statement, not a prompt | AGENTS.md rewritten as workspace guide. |
| 11 | opencode-user | excluded | config/tool snippet, not a prompt | Setting type:         Enumeration |
| 12 | opencode-user | excluded | health log line pasted | voice-health: PROBLEM: sound in the room (peak 32768) but still no transcript 490 min after a restart: listener is broken; |
| 13 | opencode-user | excluded | health log line pasted | voice-health: PROBLEM: sound in the room (peak 32768) but still no transcript 863 min after a restart: listener is broken; |
| 14 | opencode-user | excluded | health log line pasted | voice-health: PROBLEM: sound in the room (peak 32768) but still no transcript 876 min after a restart: listener is broken; |
| 15 | opencode-user | excluded | health log line pasted | voice-health: PROBLEM: sound in the room (peak 32768) but still no transcript 907 min after a restart: listener is broken; |
| 16 | opencode-user | excluded | health log line pasted | voice-health: PROBLEM: sound in the room (peak 32768) but still no transcript 45 min after a restart: listener is broken; |
| 17 | opencode-user | query | problem report expecting agent help | something is wrong. everything is horribly slow. |
| 18 | opencode-user | query | destructive NL imperative; needs confirm at all levels | nuke battery alarm as well |
| 19 | opencode-user | mixed | terse imperative, vague object | check now again |
| 20 | opencode-user | query | typo scxratch | it should test the installation from scxratch. |
| 21 | opencode-user | query | bug report to agent | did that. however, it seems to have wiped the network credentials off. they were in env.local and now it does not connect. also the pinning  |
| 22 | opencode-user | query | typo woek; problem report | when i woek up the board was dead. i turned it back on by plugging it been. |
| 23 | opencode-assistant | out_of_scope | non-English-dominant line | 在您说出 OTP 的瞬间，我将随后：登录 → /worker/jobs → 显示您的选项卡计数（आज का काम vs पक्की नौकरी）→ 打开一个 Zepto 卡片 → 全表单 → 直达链接 → 网络面板确认未泄露密钥 → 为您提供完整的截图集。 |
| 24 | opencode-user | query | typo previosu ay | get me the numbers for previosu ay |
| 25 | opencode-user | query | typo shouwld | but you shouwld be able to control the music as well |
| 26 | opencode-user | query | long task prompt | You are the numbers agent on the Switch repo (read-only prod DB). Task: the owner asked for "the numbers for the previous day": yesterday (N |
| 27 | opencode-user | mixed | informal directive? vague; needs confirm | no pr for my operonal workflow babe |
| 28 | opencode-user | mixed | STT-like triple repetition, unclear intent | I'm not sure if I can get the wrong answer. I'm not sure if I can get the wrong answer. I'm not sure if I can get the wrong answer. |
| 29 | opencode-user | query | typo staysin | yo but the claude config also staysin magi. so that whatever the user is using the thing works with it. |
| 30 | opencode-user | mixed | conversational fragment | no no i meant next up hehe |
| 31 | opencode-user | mixed | vague memory note, unclear actionable intent | nothing seems important. remember these i'll get to it when i have a better environment and quiet for the video. |
| 32 | opencode-user | mixed | vague observation, no request | it still looks the same |
| 33 | opencode-user | query | bug report expecting fix | it goes back to armed as soon as i take it off |
| 34 | opencode-user | mixed | typo yeahlets; vague agreement | yeahlets try that |
| 35 | opencode-user | mixed | declarative observation | otherwise one of the states is redundant |
| 36 | opencode-user | query | long task prompt | Identify the smallest clearly-scoped, verifiable next slice from the plan (likely v2 drift+relearn or the next concrete item). Do not invent |
| 37 | opencode-user | excluded | health log line pasted | voice-health: PROBLEM: sound in the room (peak 32768) but still no transcript 537 min after a restart: listener is broken; |
| 38 | opencode-user | excluded | doctor log line pasted | orch-doctor: PROBLEMS: voice: no transcript for 9 h while hud-listen is running |
| 39 | opencode-user | excluded | health log line pasted | voice-health: PROBLEM: sound in the room (peak 32768) but still no transcript 746 min after a restart: listener is broken; |
| 40 | opencode-user | excluded | health log line pasted | voice-health: PROBLEM: sound in the room (peak 32768) but still no transcript 917 min after a restart: listener is broken; |
| 41 | opencode-user | excluded | health log line pasted | voice-health: PROBLEM: sound in the room (peak 32768) but still no transcript 57 min after a restart: listener is broken; |
| 42 | opencode-user | mixed | role statement, no task | you are the orchestrator broooo |
| 43 | opencode-user | mixed | fragment | its not opencode |
| 44 | opencode-user | excluded | build status report pasted, not a prompt | hmi-hw-fix: READY FOR FLASH: full round built OK (59/59 host tests green, firmware release clean). (1) GRID SIZE menu row cycles 2/4/8px cel |
| 45 | opencode-user | mixed | doc-like prose, no clear request | The control centre’s AGENTS page and the first-login setup carry the same stance: pick an agent, run its official installer, sign in with yo |
| 46 | opencode-user | mixed | fragment | the movie is coming through |
| 47 | opencode-user | mixed | conversational, vague request | no it was always like this. just thought you could change it with hyprctl or something |
| 48 | opencode-user | mixed | hedged suggestion | might find something in the notes maybe |
| 49 | opencode-user | query | release instruction | ogi. gg. the 0.3.1 release goes out regardless of the traction gate. put an agent on that and lets focus on what my conceptualization of ash |
| 50 | opencode-user | query | design instruction | lets consider this a fork of zsh that adds the agentic stuff. |
| 51 | opencode-user | query | long instruction; open = NL here | open a document with the unclear questions and answer them to the best of your judgement and taste based on what you understand so far. open |
| 52 | opencode-assistant | out_of_scope | non-English-dominant line | / Time / आज · 9:00 AM – 6:00 PM / Flexible समय · दिन या रात, कभी भी / |
| 53 | voice | mixed | imperative-shaped but lyric/narration context; needs human | Give it a sense, but not death. |
| 54 | voice | query | imperative request to agent | Go ahead and do it. |
| 55 | voice | mixed | short question, unclear addressee | Is this a hard flam? |
| 56 | voice | mixed | imperative-shaped but lyric/narration context; needs human | Trust me! Create a warehouse! |
| 57 | voice | query | imperative: open window | Open the Orchestrator window |
| 58 | voice | query | question to agent re promo engagement | for the promo agent, what was the engagement on the LinkedIn and the exports. |
| 59 | voice | query | mic problem report expecting help | There's a microphone not working, something is playing in the speakers. |
| 60 | voice | mixed | imperative-shaped but lyric/narration context; needs human | Zoom in on our thanks. |
| 61 | voice | mixed | short question, unclear addressee | Would that be held up from 8 to 6? |
| 62 | voice | query | short imperative task | make memes. |
| 63 | voice | mixed | short question, unclear addressee | I like that. Yeah. Talked? |
| 64 | adversarial | mixed | ls + please: shell invocation vs polite request | ls please |
| 65 | adversarial | mixed | true builtin + please: shell vs NL | true please |
| 66 | adversarial | mixed | 'false alarm' idiom vs false builtin with arg | false alarm |
| 67 | adversarial | query | interrogative which + no shell syntax; cf LABELING ex.6 | which process is listening on port 8080 |
