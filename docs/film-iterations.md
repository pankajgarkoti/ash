# ash launch film: iteration log

Date: 1 Dec 2026. Branch: `brand/launch-film`. Four distinct versions were built and reviewed. No MP4, no ffmpeg, no external assets, no network. Each file is one self-contained HTML document with a programmatic Web Audio soundtrack.

## Files

| file | what it is | length |
|---|---|---|
| `docs/launch-film-v1.html` | iteration 1, "signal" | 72 s |
| `docs/launch-film-v2.html` | iteration 2, "terminal noir" | 68 s |
| `docs/launch-film-v3.html` | iteration 3, "proof" | 76 s |
| `docs/launch-film-v4.html` | iteration 4, "final cut" | 84 s |
| `docs/launch-film.html` | promoted copy of v4, the chosen film | 84 s |
| `docs/launch-preview.html` | unchanged interactive terminal replay companion | interactive |

## Data discipline

The first draft contained two claims that could not be sourced and were removed in every iteration:

- **"132 tests"** is not a number found anywhere in the repo. The suite had **115 `def test_` methods** across `tests/*.py` when the films were made, and all iterations use that historical count. The current suite has **154 tests** (`python3 -m unittest discover -s tests`); see `docs/release-beta.md`.
- **`ash_propose decision=confirm attempt=1 risk=destructive acted=false`** style gate lines do not exist in the captured dump or any fixture. They were replaced with the real captured line from `soak-transcripts.txt` (task3-gated, 22:04 UTC) and the real policy rules from `README.md` and `docs/agent-loop.md`.

Every number in the films is traceable:

- 8 merged PRs: `git log` shows PR #1 through #8.
- 115 unit tests at film time: `grep -h "def test_" tests/*.py | wc -l` (the current count is 154).
- 0 secret leaks in sink: `data/e2e-report.md`, `secret_leak | 0` (the adversarial stdout finding noted there is deliberately not claimed).
- L0–L3: `README.md` policy table and `docs/agent-loop.md`.
- FP 0.36% eval / 0.41% probe, recall 86.55% full / 69.88% honest: `docs/release-beta.md` and `docs/shell.md`.
- Nine sessions, 22:03 to 23:07 UTC, 30 Nov 2026: `docs/soak-transcripts.txt`.
- All terminal and montage lines are verbatim from `docs/soak-transcripts.txt`, including the `[REDACTED]` token exactly as it appears in ash's sink. No invented transcript lines, no personal messages, no secrets.

## Iterations

### v1, signal (72 s)

First serious pass over the draft. Added a real-line cold open, typewriter reveal for captured lines, count-up statistics, a four-level policy dial, a nine-session capture montage, an audio spectrum visualiser, and a four-act score that adds bass, kick, hats, arp and a final shimmer as the film moves from problem to proof.

Why: the draft cut flatly between static cards. Typed reveals and a building arrangement give the data a rhythm and make the reveals land.

Found during review: the timeline depended on `requestAnimationFrame`, so timed cues could be skipped when frames stalled; the gate card was always fully visible, weakening the reveal.

### v2, terminal noir (68 s)

Deliberately different direction. Black and green phosphor, CRT scanlines and flicker, 128 BPM driving 16ths, glitch-step scene cuts, a boot sequence, a rapid-fire burst of six real `ash-ask` queries, a stacked policy readout with a lock, and a time-domain oscilloscope instead of bars. The proof scene uses paired stat cells and the session timeline moves to a timestamp strip.

Why: test whether a harder, faster, more "live terminal" tone carried the story better than v1's cooler editorial look. It does for texture, but the one-line-at-a-time burst left too much empty space and the cold open lost some emotional weight.

### v3, proof (76 s)

Third direction, cinematic editorial. Letterbox bars, staggered letter slam on the title, split-screen quote versus terminal, a four-card policy dial that cycles L0 to L3, count-up stats plus four animated metric bars, a seven-session timeline and a streaming feed of real queries. Score slowed to 96 BPM with a warmer pad, a two-second riser into the end card and a resolving impact.

Why: give the proof real cinematic scale and make the "you choose the level" idea visible rather than just spoken. This is where the strongest structure appeared.

Found during review: the frame-drop issue was real, not theoretical. Cues inside scene time windows were skipped when the browser paused rendering. Fixed by moving all timed cues out of the window checks and firing them by elapsed time.

### v4, final cut (84 s)

Chosen version. Combines the best of all three passes:

- v1's cold open, now a split screen with the real task3 line beside the stake.
- v2's rapid-fire burst, improved so previous real lines stay on screen dimmed while each new one hits, with a short blip per hit.
- v3's split transcript scene, policy dial, metric bars, session timeline and query feed.
- A new end card with the actual opt-in command and the closing line.
- Four-act score: sparse pad and pulse, then bass and kick, then snare, hats and arp, then a high shimmer, riser at 70 s and impact at 72 s.
- Timeline driver changed from `requestAnimationFrame` to a 33 ms interval so every cue fires even if frames are dropped, with explicit interval cleanup on end and replay.

Why this one: it has the clearest emotional arc (stake, scrutiny, agency, proof, opt-in), the densest use of real captured material, the most built soundtrack, and it is the most robust of the four.

## Verification

- `node --check` was run on the extracted script of every version (v1, v2, v3, v4), the promoted `launch-film.html`, and the companion `launch-preview.html`. All passed.
- Rendered v1, v2, v3 and v4 in a local Chrome session and inspected screenshots of the cold open, transcript, burst, gate, proof, capture and opt-in scenes. No console errors were observed; the timeline, typewriter, count-ups, dial, metric bars and spectrum/oscilloscope all rendered.
- Runtime check on v4 before the timing fix showed cues being skipped when the test browser suspended rendering; after the timer-driver fix all cues fire from elapsed time.
- Self-contained check: no `src=`, no `href=` to remote assets, no `fetch`, no `XMLHttpRequest`, no audio files. Sound is oscillators and generated noise buffers only.

## Boundaries

No owner browser tabs were touched. No credentials, OTP, CAPTCHA or personal messages were handled. No merge. No ffmpeg or MP4 render. No new agent spawns. The companion `launch-preview.html` is unchanged.
