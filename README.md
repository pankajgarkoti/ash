<p align="center">
  <strong style="font-size:2.4rem;letter-spacing:-.06em">ash</strong>
</p>

<p align="center"><strong>The shell is the agent. Replace zsh with ash and you have a coding agent at all times, with no extra dependencies.</strong></p>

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

---

Opencode and Claude Code are agents that have a shell. ash is a shell that is
the agent. One prompt takes plain commands and plain English in the same
session, with no mode switch, no handoff, no second process and no separate
app. A question that needs a model makes one bounded call to the configured
provider. Everything else stays in the shell. Replacing zsh with ash adds no
runtime of its own: no Python, no Node, no Electron, no daemon and no model
server. Routing runs on device on CPU, with the weights compiled in.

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

One binary, `Src/zsh`, stripped, 3,264,456 bytes, with the router weights
compiled in. About 10 MB peak RSS. No runtime interpreter, no model file to
ship, no wrapper and no model server. It links system `libcurl`, `libsqlite3`
and OpenSSL, all present in standard installs.

Releases publish the single binary. To build from source you need a C compiler
and those three development libraries.

## Licence

The zsh licence for the shell, plus the ash additions in this repository. See
`LICENCE`.
