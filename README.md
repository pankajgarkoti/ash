<h1 align="center" style="font-size:3rem;letter-spacing:-.06em;margin-bottom:0">ash</h1>

<p align="center"><sub>zsh fork with an embedded agent inside</sub></p>

<p align="center"><strong>The shell is the agent.</strong></p>

<p align="center">Make ash your default shell and you have a coding agent at all times, with no extra dependencies.</p>

<p align="center">
  <img src="https://img.shields.io/badge/zsh-5.9.999.3--test-3b82f6?style=flat-square" alt="zsh version">
  <img src="https://img.shields.io/badge/build-single%20binary-22c55e?style=flat-square" alt="single binary">
  <img src="https://img.shields.io/badge/zsh%20test%20suite-75%2F0%2F3-22c55e?style=flat-square" alt="zsh test suite">
  <img src="https://img.shields.io/badge/licence-zsh-3b82f6?style=flat-square" alt="licence">
</p>

<p align="center">
  <a href="assets/ash-launch.mp4"><img src="assets/ash-launch-poster.png"
     alt="ash: a red C build goes green, inside the shell" width="100%"></a>
</p>

<p align="center"><sub>112 second cut, one continuous shell session. <a href="assets/ash-launch.mp4">Watch the mp4</a>.</sub></p>

<p align="center"><strong>Maximum power to weight ratio of any coding agent.</strong></p>

<p align="center">It replaces your zsh wholesale and adds a tiny agentic loop. Because it is the shell, it has unrestricted access to your shell. That tiny shift in perspective lets it outperform full blown harnesses on most tasks.</p>

---

Opencode and Claude Code are agents that have a shell. ash is a shell that is
the agent. One prompt takes plain commands and plain English in the same
session, with no mode switch, no handoff, no second process and no separate
app. A question that needs a model makes one bounded call to the configured
provider. Everything else stays in the shell. Making ash your default shell adds
no runtime of its own: no Python, no Node, no Electron, no daemon and no model
server. Routing runs on device on CPU, with the weights compiled in.

## What it can do now

Long playground sessions took ash from a shell with an agent to a complete
editing and task path. It is still one stripped C binary, with the router
weights compiled in.

- Plain commands and plain English share one prompt. Nothing is routed to a
  model unless the local router says the line is a question.
- No policy layer, allowlist, confirmation tier or keyword request
  classification. Every proposal runs immediately at every level.
  `ASH_AGENT_ENABLED` is the only opt-in.
- No numeric turn ceiling. Transcript, output and context windows stay bounded.
- Images reach the transcript and both provider wires as structured parts.
- Standing instructions load from `AGENTS.override.md`, `AGENTS.md` and
  `CLAUDE.md`, from global scope through parent directories to the current
  directory. The prompt itself teaches that order, plus how to find and read
  `SKILL.md` files with the shell. Nested instructions are discovered from
  paths in commands that actually ran.
- Commands run in the foreground in the owner's own zsh process until they
  finish. An agent `cd` or `export` changes the real prompt state and the
  prompt redraws from it. There are no background jobs, shell ids, output
  files or later completion notifications.
- A turn that executes a tool call always gets one more pass, capped and
  audited, so the agent gives a final reply instead of ending on a tool call.
- Intermediate replies stay visible, long commands display as one line, and
  leaked protocol markup is not executed or shown in final replies.
- Earlier message-array elements are byte-identical across turns. In a
  five-turn real provider wire session, prefix reuse measured 99.6 to 99.8
  percent from turn two onward, with the cached prefix growing from about 6.5
  KB to 16.7 KB. That is wire-level prefix reuse, not a billed cache claim.
- Ash shells can act as orchestrator agents with `orch spawn ... --type ash`.
  Simple bounded work goes there; heavy implementation stays with opencode.
- Verification on the latest build: 339 C unit checks, 20 smoke tests, router
  parity 408/408, zsh pty suite 75 successful, 0 failures, 3 skipped, and 219
  Python unit tests. Every major change was also driven in the playground with
  real provider turns.

## Install in one line

```sh
curl -fsSL https://raw.githubusercontent.com/pankajgarkoti/ash/master/install.sh | bash
```

Prefix the `bash` with `sudo` (`| sudo bash`) to install into a writable system
bin directory. The installer never calls sudo itself. It detects Linux or macOS
on x86_64 or arm64, fetches the matching `ash-<os>-<arch>` binary from the
latest GitHub release and checks its published `.sha256` file. If that release
has no binary for your platform, it checks for a C compiler, make, and the
curl, sqlite3 and OpenSSL development headers, then builds from source. The
v0.1.1-beta tag predates the C fork, so the build falls back to `master` with a
printed note when the tag source has no `configure` or `Src/zsh.mdd`. The
`Release assets` GitHub Actions workflow builds and uploads all four binaries
plus `.sha256` files on each published release, using the tag when it contains
a buildable fork and `master` otherwise. Before
installing it checks that the binary reports a zsh version and supports basic
zsh syntax (arrays and `print -r`), so it cannot install busybox ash by
mistake. It never changes your login shell, `/etc/shells` or any shell config
file, and it never overwrites an existing zsh binary. A non-zsh `ash` already
at the target path, such as busybox ash, is replaced. The first writable system
bin dir is preferred; otherwise the binary goes to `~/.local/bin/ash`, then
`~/.local/lib/ash/bin/ash`. Every skip and replacement is printed. Re-running
with the same binary is a no-op. If the chosen directory is not on `PATH`, the
installer prints the line to add yourself.

```sh
ash --version
```

The agent stays off until you opt in with `ASH_AGENT_ENABLED=1` in your own
shell config.

## Quickstart

```sh
./configure && make
./Src/zsh -i
```

Put this in `~/.ashrc` (or `./.ashrc` for one project):

```sh
ash_provider "opencode"
ash_model "opencode-go/hy4-flash#high"
ash_level L1
ash_turns 2
# ash_debug on
```

Then opt in from `~/.zshrc`:

```sh
export ASH_AGENT_ENABLED=1
source /path/to/ash/ash/ash.zsh
```

`ASH_ROOT` points at this checkout for the agent code,
`ASH_ZSH_ROOT` at the same checkout for the widgets. Both default here.

## One prompt, both kinds of line

The prompt is your own. Type a command and it runs. Ask a question in plain
words, no prefix needed, and ash answers in the same session.

```text
[ ash-loop-play  ] > what files are in this directory
> ls -1A
The directory contains README.md, scratch.
[ ash-loop-play  ] > ls -1A | wc -l
2
[ ash-loop-play  ] >
```

Every command ash runs is shown as a `> ` line, then one short answer. No
exit codes, no internal markers, no blank line between the question and the
first command. Set `ASH_DEBUG=1` to see turns, stop reasons, exit codes and
`[ash done]` instead.

## Everything still runs

ash is zsh with the agent in the same surface. Same prompt, keybindings,
completion, history, jobs and scripts. The zsh project test suite runs under a
real tty with **75 scripts successful, 0 failures, 3 legitimate skips**. Plain
commands never go through a model. That compatibility is what makes replacing
zsh with ash safe: every command and script you run today keeps running.

## Routing

Every accepted line is a decision made on device, in C, with a tiny local
model. **0.04 ms p99** for the classical path, about **5 ms** with the tiny
head, against a 50 ms ceiling.

The router is hybrid+CNN: a 59,735-token classical Naive Bayes, an
8,192-weight hashing logistic regression, and a 414 KB character CNN, loaded
once, serving many decisions over a Unix socket. It sees accepted lines, not
keystrokes. All inference is local and CPU-only. **No LLM is involved in
routing.** The provider model is called only when the router says `query`, one
bounded call per turn.

## Providers

One loop, many providers. Keys come from the environment or a 0600-checked
file, are never printed, and `ASH_OFFLINE=1` refuses remote calls.

<details>
<summary>Full provider reference</summary>

| provider | endpoint | auth |
|---|---|---|
| `opencode` | `opencode.ai/inference/go/openai/v1` | stored credential, read at call time |
| `codex` | `api.openai.com/v1` | `~/.codex/auth.json` or `OPENAI_API_KEY` |
| `openai` | `api.openai.com/v1` | `OPENAI_API_KEY` |
| `openrouter` | `openrouter.ai/api/v1` | `OPENAI_API_KEY` |
| `groq` | `api.groq.com/openai/v1` | `OPENAI_API_KEY` |
| `together` | `api.together.xyz/v1` | `OPENAI_API_KEY` |
| `mistral` | `api.mistral.ai/v1` | `OPENAI_API_KEY` |
| `deepseek` | `api.deepseek.com/v1` | `OPENAI_API_KEY` |
| `gemini` | `generativelanguage.googleapis.com/v1beta/openai` | `OPENAI_API_KEY` |
| `xai` | `api.x.ai/v1` | `OPENAI_API_KEY` |
| `ollama` | `localhost:11434/v1` | none, local |
| `anthropic` | `api.anthropic.com/v1` (native messages format) | `ANTHROPIC_API_KEY` |
| `custom` | `ash_base_url` | `ash_api_key_env` or `ash_key` |

</details>

All OpenAI-compatible presets share one `/chat/completions` wire shape,
Anthropic uses its native `/messages` shape with `anthropic-version`. Add a
preset or override the base URL with `ash_base_url`.

## Configuration

`.ashrc` is plain zsh-like data, never executed. Precedence: `~/.ashrc`, then
`./.ashrc`, then `ASH_*` environment variables.

| key | meaning | default |
|---|---|---|
| `ash_provider` | one of the providers above | `opencode` |
| `ash_model` | `<model-id>#<effort>` | `opencode-go/hy4-flash#high` |
| `ash_base_url` | required for `custom` | preset endpoint |
| `ash_api_key_env` | env var holding the key | none |
| `ash_key` | 0600-checked file or literal | none |
| `ash_turns` | optional bound: absent, `0`, `inf` or `unlimited` means no numeric cap; a positive value is capped at 500 | unlimited |
| `ash_level` | `L0` through `L3`, all with full execution authority | `L1` |
| `ash_debug` | full detail display | off |

Every proposal runs immediately, at every level, including state-changing,
destructive and network commands. There is no policy layer, no allowlist, no
confirm tier and no keyword classification: the model decides what to do and
when to finish. The loop self-stops on `done`, a provider error, a duplicate
stall with no pending work, an explicit `ash_turns` bound, or an interrupt.
Without a bound there is no numeric turn ceiling. `ASH_AGENT_ENABLED` is the
owner's opt-in switch for the agent path, not a policy layer.

## Build and distribution

One binary, `Src/zsh`, stripped, 3,284,968 bytes, with the router weights
compiled in. About 10 MB peak RSS. No runtime interpreter, no model file to
ship, no wrapper and no model server. It links system `libcurl`, `libsqlite3`
and OpenSSL, all present in standard installs.

Releases publish the single binary. To build from source you need a C compiler
and those three development libraries.

## Licence

The zsh licence for the shell, plus the ash additions in this repository. See
`LICENCE`.
