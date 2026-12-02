# ash

ash is zsh, unchanged except where agentic behaviour is displayed. This repo
is the zsh fork. The agentic loop is **pure C**, compiled into the single
`Src/zsh` binary. No Python, no `opencode` CLI wrapper, no host interpreter at
runtime. You can publish one binary, like zsh. The zsh Test suite still passes.

Training, eval and legacy Python artefacts stay in `data/`, `models/` and
`src/` as reference only. They are never read at runtime.

## Quickstart

Only gcc, make, ncurses, libcurl and sqlite3 development headers are needed.
The build links `-lcurl -lsqlite3` (both present on the host); JSON is parsed
by a vendored header-only parser (`Src/ash_jsmn.h`).

```sh
./configure && make
./Src/zsh -i
```

From that same checkout, opt in from `~/.zshrc`:

```sh
export ASH_ROOT="$PWD"           # this checkout
export ASH_ZSH_ROOT="$ASH_ROOT"  # same repo
export ASH_AGENT_ENABLED=1
source "$ASH_ZSH_ROOT/ash/ash.zsh"
```

Put this five-line `.ashrc` in `~/.ashrc` (or `./.ashrc` for one project):

```sh
ash_provider "opencode"
ash_model "opencode-go/hy4-flash#high"
ash_level L1
ash_turns 2
# ash_debug on
```

`opencode-go/hy4-flash#high` is the default because it answers on the direct
endpoint (about 4.5 s per call). Full `opencode-go/hy4` times out there.

## Normal display

Ask a question at the prompt. The shell shows the commands it ran as `> `
lines, then one short final answer:

```
> find . -name '*.py' | wc -l
> git status --short
37 Python files, and the tree is clean.
```

Debug mode (`ASH_DEBUG=1` or `ash_debug on`) shows turns, the stop reason,
per-command exit codes, command output and `[ash done]`.

## Providers

All providers are direct HTTPS, one bounded call per turn. Keys come from
`ash_api_key_env <NAME>` (environment) or a 0600-checked `ash_key` line. They
are never printed, logged or written to a transcript. `ASH_OFFLINE=1` refuses
every remote call.

- `opencode` (default): stored opencode-go credential (SQLite, 0600).
- `codex`: `~/.codex/auth.json` or `OPENAI_API_KEY`, OpenAI/Codex endpoint.
- OpenAI-compatible, configurable `ash_base_url`: `openai`, `opencode-go`,
  `openrouter`, `groq`, `together`, `mistral`, `deepseek`, `gemini`, `xai`,
  `ollama` (local, no key), and any `custom` base URL.
- `anthropic`: Anthropic-native messages endpoint (`x-api-key`,
  `anthropic-version`), so Claude models work directly.

`.ashrc` keys: `ash_provider`, `ash_model`, `ash_base_url`,
`ash_api_key_env`, `ash_key`, `ash_turns`, `ash_level`, `ash_debug`. Every
value is bounded and every key has an `ASH_*` environment override.

## Loop

Router-first at every level. `?` forces a query, `!` forces the shell, both
after routing. Default Enter behaviour is exactly zsh except where agentic
behaviour is displayed. Turns are bounded (`ASH_TURNS`, max 8), one provider
call per turn, self-stop on `done` or the bound. A policy gate runs on every
turn: L0 denies all, L1..L3 immediately execute admitted proposals, with a
per-proposal attempt cap, no duplicate execution and no hidden retries.
A repeated command is suppressed, not treated as completion; a grounded stop
fires only for a read-only query already answered by fresh output, while a
state-changing task is driven to its writes. `state:` never mutates state.
Final replies are short, grounded in fresh command output, and interim
"I will ..." narration is discarded; unresolved referents are asked about,
never invented. Transcripts are redacted, sessions are per-pid
(`ASH_SESSION_SHARED=1` opts in to sharing).

## Router in the binary

`Src/ash_router_model.h` is a generated, checked-in header holding the
classical Naive Bayes (59735-token vocab), the 8192-weight hashing logistic
regression, and the small char CNN. `Src/ash_router.c` implements all three in
C. The build compiles the weights into `Src/zsh`, so routing reads no model
file at runtime. `tools/export_router.py` regenerates the header from the
`models/` artefacts. On a 408-line labelled sample the C router matches the
Python converged router exactly (408/408 labels and confidences).

## Tests

```sh
make check            # the zsh project Test suite
make ash-unit-test    # pure-C unit harness (stub HTTP, no network)
ASH_SMOKE_FAKE_REPLY=SMOKE-BASELINE ./ash/smoke-test.sh ./Src/zsh
python3 tools/router_parity.py
```

## Single binary

`Src/zsh` is the product. It links only system libs already present
(`libcurl.so.4`, `libsqlite3.so.0`, plus ncurses/libdl/libm). Our own code is
pure C. Everything display-related that is not the prompt, spinner and echo
lives in the binary; `ash/ash.zsh` keeps only the ZLE widgets.
