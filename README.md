# ash

ash is a local-first shell layer that records redacted transcripts of the commands you accept and, if you opt in, lets a small agent answer explicit questions. Since v0.1.1-beta the agent has full autonomous execution authority: at L1 and above it runs the exact command it proposes, with no confirmation step. Routing and inference stay on your machine; the only remote call is the optional, bounded agent turn.

**Status: v0.1.1-beta, scoped and opt-in.** Nothing here changes your default shell. This is for people who want a local router, an auditable JSONL transcript and a deliberately blunt agent loop. It is not for people who expect the agent to ask permission, and it is not a general-purpose assistant router. The router is English-only. See [release notes](docs/release-beta.md).

> The current beta supersedes `v0.1.0-beta`, which was a propose-only build. Do not use the old notes as a guide.

## Install and quick start

You need zsh, Python 3 with PyTorch for the shipped CNN router head, and the ash repo at `~/Desktop/code/ash`. All inference is local and CPU-only. The optional agent turn uses whatever provider auth the `opencode` CLI already has configured.

### Path A: stock zsh hooks (lightweight, about two minutes)

Set the opt-in gate *before* sourcing, since the `ash-ask` function is defined only when the gate is on:

```sh
cd "$HOME/Desktop/code/ash"
export ASH_ROOT="$PWD"
export ASH_AGENT_ENABLED=1          # omit to stay observability-only
source "$ASH_ROOT/zsh/ash.zsh"      # add this line to ~/.zshrc to keep it
```

Verify in about a minute:

```sh
ash-ask "? Reply with exactly: reply: OK"                  # one bounded provider call
ls -t ~/.local/state/ash/sessions/*.jsonl | head -1 | xargs tail -3
python3 -m unittest tests.test_ash_ni -v                    # non-interactive path
```

The hooks write `command_start` and `command_end` events with redacted command text and a logged router decision. They do not capture keystrokes, reroute typed commands or install a ZLE widget. Every accepted line still runs normally. `?something` and `!something` are ordinary shell text here; use `ash-ask "? ..."` to invoke the agent explicitly. Full detail is in [docs/shell.md](docs/shell.md).

For plain SSH and non-interactive shells, install the shims once:

```sh
ASH_ROOT="$HOME/Desktop/code/ash" "$ASH_ROOT/bin/ash-install.sh"
```

This links `ash-ask` and `ash-run` into `~/.local/bin`, writes the opt-in defaults to `~/.config/ash/env` and sets `BASH_ENV` for non-interactive bash. For sshd to honour `~/.ssh/environment`, set `PermitUserEnvironment yes` in `sshd_config`. Then:

```sh
ssh host 'ash-run "ls ~/src/*.py | wc -l"; ash-ask "? What did the count print?"'
```

`ash-run` executes only what you typed and attaches up to 4000 characters of redacted, policy-checked output to the transcript. It never runs agent output.

### Path B: ash-zsh fork (full integration, build and smoke pass)

The fork adds native C command hooks, an `ash-ask` builtin and a `Ctrl-X a` ZLE widget. Its default branch is still the reply-only build at `b9a5f468`. The execution work is on `ash/auto-execute` at `683a569ae`: it builds and its offline smoke suite passes all five cases. It is **not** the fork default yet. Check out that branch if you want execution in the shell.

```sh
git clone https://github.com/pankajgarkoti/ash-zsh.git ~/Desktop/code/ash-zsh
cd ~/Desktop/code/ash-zsh
git checkout ash/auto-execute        # execution branch; omit for reply-only default
./configure && make
./Src/zsh --version                  # verify the binary runs
ASH_SMOKE_FAKE_REPLY=OK ./ash/smoke-test.sh ./Src/zsh    # offline; exits 0
sudo make install                    # optional; ./Src/zsh works directly
```

Then put this in `~/.zshrc` and start the fork as your shell:

```sh
export ASH_ROOT="$HOME/Desktop/code/ash"
export ASH_ZSH_ROOT="$HOME/Desktop/code/ash-zsh"
export ASH_AGENT_ENABLED=1          # opt-in gate; omit to stay observability-only
export ASH_LEVEL=L1                 # L0 denies all execution
source "$ASH_ZSH_ROOT/ash/ash.zsh"
```

Press `Ctrl-X a` to open the `ash> ` minibuffer. One bounded agent turn runs, and the reply or the execution result is shown in the minibuffer; nothing is inserted into your command line. Do not also source the stock `ash/zsh/ash.zsh` in the fork, or command events will be duplicated. Set `ASH_NATIVE_DISABLED=1` if you prefer the stock hooks. Fork details, event schema and rebase steps are in [docs/zsh-fork.md](docs/zsh-fork.md).

## The opt-in gate

`ASH_AGENT_ENABLED=1` (also `true` or `yes` for the shim) is the only human gate for the agent. With it off, `ash-ask` exits 2 and writes no agent event. With it on, the agent runs one provider call per explicit turn, and at L1+ it executes admitted proposals itself. The provider is the official `opencode` one, configured in `.ashrc` (`ash_provider`, `ash_model`, `ash_debug`; sample at `config/ashrc.sample`): direct HTTPS calls with the stored opencode credential, read at runtime and never printed. `ASH_PROVIDER_MODE=cli` keeps the CLI wrapper as an explicit fallback. `ASH_OFFLINE=1` refuses the remote call. See [docs/agent-loop.md](docs/agent-loop.md).

## Execution authority and policy levels

At L1, L2 and L3 both `allow` and `confirm` decisions execute the exact proposed command immediately, including state-changing, destructive and outward commands, with no confirmation step. `deny` blocks execution and L0 is deny-all. Every execution emits a redacted `ash_exec` line and an `agent_exec` transcript row with `acted:true`. The owner explicitly accepted this authority and its risk on 1 Dec 2026. `ash-confirm` is no longer the execution path; it survives as an optional manual replay tool for records that never auto-executed ([docs/confirm.md](docs/confirm.md)).
Phase 1 still only logs the route and never intervenes. The standalone agent loop's `propose:` gate reads its level from `.ashrc` (`ash_level`, default L1) and applies these rules to proposals. The zsh hooks do not run proposals. The provider is the official `opencode` one, configured via `.ashrc`: direct HTTPS calls to the model named by `ash_model` (default `opencode-go/glm-5.3#high`), with ash's protocol as the system message, the transcript as user data, and the stored credential read at runtime and never printed. `ash_provider "cli"` keeps the CLI wrapper as an explicit fallback. See `docs/agent-loop.md`.

The loop is one turn by default; `--turns N`, `ASH_TURNS` or `.ashrc`'s `ash_turns` selects a bounded multi-turn loop (hard maximum 8) that self-stops on `done` or reports `max-turns`. In normal mode the pane shows only the query's result (command outputs and the final reply); `ash_debug on` or `ASH_DEBUG=1` additionally exposes turn counts, the stop reason, per-command exit codes and an audit summary.


To enable multi-turn in the zsh playground, export the value in the rc that starts the shell, before sourcing the fork's `ash.zsh`:

```sh
export ASH_TURNS=3
export ASH_ASK_TIMEOUT=180
```

Then one ask can drive several steps, for example `? In scratch/note.txt, add a line called SECOND, then add a line called THIRD, then report the line count and stop.` The sink `agent_query` row should show `"turns": 3`, and the transcript should contain `agent_turn_start`, one `agent_turn_end` per turn, and one `agent_done` with the stop reason. If it still shows `"turns": 1`, the variable is not in the bridge process environment.

| Level | Name | Behaviour |
|-------|------|-----------|
| L0 | shell-only | Router off. Every proposal is `deny`; nothing executes. |
| L1 | conservative (default) | Only `?` or unmistakable English NL admits a proposal. `allow` and `confirm` both execute immediately. |
| L2 | balanced | L1 plus syntax/not-found fallback. All admitted decisions execute, including destructive and outward `confirm`. |
| L3 | adventurous | L2 plus semantic repair. Two attempts per exact command; a third repeat is denied. Distinct commands each start at attempt 1. |

Destructive and outward commands keep the `confirm` decision at every admitting level, but under this authority `confirm` means "execute now", not "wait for approval". The attempt count is per exact command, so distinct commands each start at attempt 1 across turns.

## Verify

```sh
python3 -m unittest discover -s tests        # 154 tests, exit 0
python3 src/e2e_harness.py --clean-only      # 6 clean scenarios, 0 unexpected, exit 0
python3 src/e2e_harness.py                   # 13 scenarios, 8 unexpected by design, exit 1
python3 src/ash_agent.py --session demo --print-prompt   # exact bounded prompt, no provider call
```

The offline e2e harness never executes fixture commands. Its `secret_leak` count is `0` across all fixtures ([report](data/e2e-report.md), [docs](docs/e2e.md)). The extended live soak on the earlier propose-only build ran 3h15m with 439 `ash-ask` provider calls and 274 gated proposals; those `acted:false` rows are historical evidence, not the behaviour of this beta. Full evidence is in the [release notes](docs/release-beta.md).

## Limits

- The router is English-only and local. Non-English lines are labelled `out_of_scope` and kept for audit. It is not a general assistant router: honest query recall is 69.88%, with eval false positives 0.36% and probe false positives 0.41%.
- There is no keystroke capture. Interactive programs (editors, ssh, REPLs, pagers, `htop`) emit start/end events only, with no screen bytes ([docs/interactive.md](docs/interactive.md)).
- The agent has no tool registry, no planner and no streaming UI. It makes one provider call per turn over a bounded, redacted prompt: 20 turns and 12000 characters by default.
- Bounded command output is attached only when the pure policy would allow the command at the current level. Sensitive output is omitted rather than stored.
- The fork's execution branch is not its default. The default fork is reply-only until that branch is promoted, and the execution branch's L1 display smoke assertion is still failing.
- Beta is opt-in. Nothing in this repo changes a default shell or installs a system package for you.

## History and research

The router corpus, eval and benchmark chronology lives in [PLAN.md](PLAN.md) under "History: router research and gate chronology". It explains why hybrid + CNN shipped and why fallback variants did not. Current behaviour is described above and in the [v0.1.1-beta notes](docs/release-beta.md).

## Project layout

```
README.md            this file
PLAN.md              original plan and router research chronology
docs/release-beta.md current v0.1.1-beta scope, evidence, limits, rollback
docs/shell.md        stock-hook install, plain SSH and non-interactive paths
docs/zsh-fork.md     fork build, widget, native events, execution branch status
docs/agent-loop.md   protocol, policy gate, config and execution mapping
docs/confirm.md      legacy manual replay tool
docs/e2e.md          unexpected-behaviour taxonomy and harness
docs/interactive.md  opaque interactive-program sessions
docs/tinylm.md       tiny-model research and measured comparison
src/ash_agent.py     agent loop, policy decision mapping and execution
src/ash_policy.py    pure risk class / level / attempt policy
src/ash_shell.py     explicit opt-in agent entry point
src/ash_sink.py      redacted, locked JSONL transcript sink
src/ash_ni.py        non-interactive command log and bounded output
src/e2e_harness.py   offline unexpected-behaviour replay harness
zsh/ash.zsh          stock preexec/precmd hooks plus non-interactive TRAPDEBUG log
bin/ash-install.sh   one-shot shim installer
config/              example zsh and bash additions
data/                redacted corpora, reports, e2e fixtures
models/              versioned router artifacts
tests/               unittest suite
```

All inference is local and CPU-only. Secrets are redacted before anything is written to `data/`. Shell stays the default; false positives are the binding constraint, not raw accuracy.
