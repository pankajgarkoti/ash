# ash v0.1.1-beta release notes

**Scoped, opt-in beta. No announcement, no default shell change.** This tag is
for people who explicitly install it. The owner thread stays open until real
users are using it. Do not publish these notes anywhere outside the repo.

This beta supersedes `v0.1.0-beta`, which was cut before autonomous execution
landed. `v0.1.0-beta` describes a propose-only build and should not be used.

## What is in the beta

- Local router with the shipped hybrid+CNN combo. All inference is local and
  CPU-only; the router sees accepted lines, not keystrokes.
- Redacted JSONL sink, either through stock zsh `preexec`/`precmd` hooks or,
  as the first-class full integration, through the `ash-zsh` fork's native C
  hooks. See `docs/zsh-fork.md`.
- Reply-only v0.1 agent loop with bounded, redacted prompt context and one
  provider call per turn.
- Pure policy gate with levels `L0` to `L3`, plus an explicit, opt-in
  `ash-confirm <id>` path. See `docs/agent-loop.md` and `docs/confirm.md`.
- Opaque interactive-program events (start/end only, no terminal bytes).
- Offline e2e unexpected-behaviour harness.

## Exact install paths

Repos on this machine: ash at `$HOME/Desktop/code/ash`, fork at
`$HOME/Desktop/code/ash-zsh`. The beta tree used for this release is
`$HOME/Desktop/code/ash-wt/beta-prep` on branch `release/beta-prep`.

Lightweight stock-hook path:

```sh
export ASH_ROOT="$HOME/Desktop/code/ash"
source "$ASH_ROOT/zsh/ash.zsh"
```

Add `export ASH_AGENT_ENABLED=1` to expose `ash-ask`. For plain SSH and
non-interactive shells, run `bash "$ASH_ROOT/bin/ash-install.sh"` once; it
links `ash-ask` and `ash-run` into `~/.local/bin` and writes
`~/.config/ash/env`. Full details are in `docs/shell.md`.

Full fork path (first-class integration):

```sh
git clone https://github.com/pankajgarkoti/ash-zsh.git ~/Desktop/code/ash-zsh
cd ~/Desktop/code/ash-zsh && ./configure && make && ./Src/zsh --version
sudo make install            # optional
```

In `~/.zshrc`:

```sh
export ASH_ROOT="$HOME/Desktop/code/ash"
export ASH_AGENT_ENABLED=1
source "$HOME/Desktop/code/ash-zsh/ash/ash.zsh"
```

`Ctrl-X a` (`^Xa`) opens the `ash-ask` ZLE widget. Do not also source the stock
`ash/zsh/ash.zsh` in the fork; use `ASH_NATIVE_DISABLED=1` if you want stock
hooks instead. Build commits, event schema, gate details, smoke test and rebase
steps are in `docs/zsh-fork.md`.

## Gates and policy levels

Shipped router gates (`models/router-v1.json`): eval FP 0.36%, probe FP 0.41%,
eval recall 86.55%, honest recall 69.88%. Latency is 0.04 ms p99 classical and
about 5 ms with the tiny head, against a 50 ms ceiling. The router is
English-only; non-English lines are `out_of_scope` and kept for audit.

| Level | Name | Behaviour |
|-------|------|-----------|
| `L0` | shell-only | Router off; sigils pass through literally. |
| `L1` | conservative (default) | Only `?` or unmistakable English natural language routes to the agent. Low confidence asks. State-changing proposals are `confirm`. |
| `L2` | balanced | L1 plus syntax/not-found fallback. State-changing is `allow`; destructive and outward are `confirm`. |
| `L3` | adventurous | L2 plus up to two semantic repair attempts; destructive and outward still `confirm`. |

Destructive and outward proposals stay `confirm` at every level that admits
proposals. `?` forces the agent and `!` forces the shell in the agent loop;
the stock shell hooks pass both through literally.

## What is proven

- Eleven PRs merged to master on top of the earlier router/data work: agent
  loop v0 (#4), propose policy gate (#7), explicit confirm path (#9), plain SSH
  and non-interactive paths (#10), launch film (#11) and full autonomous
  execution (#12), among them.
- 154 tests in the full `unittest` suite on this tree.
- Extended live VM soak: 11,716 seconds (3h15m16s), 439 real `ash-ask` provider
  calls, 369 `agent_reply` rows, 274 `agent_action` rows. All 274 observed
  proposals had `acted:false`. Report and evidence paths:
  `/home/pankajgarkoti/Desktop/code/ash-wt/live-agent/docs/live-vm-soak.md`.
- Offline e2e harness: 13 replayed scenarios (6 clean, 7 adversarial), 8
  unexpected events from the deliberately adversarial fixtures, `secret_leak`
  count `0`. The `--clean-only` green check replays 6 scenarios with 0
  unexpected events and exits 0. See `data/e2e-report.md` and `docs/e2e.md`.

## Execution policy: full authority at L1+

The agent executes the command it emits at L1, L2 and L3, including
state-changing, destructive and outward commands, with **no confirmation
step**. Each execution emits `ash_exec` with outcome, exit code and redacted
command, and appends an `agent_exec` row with `acted:true`. `deny` never runs
anything and L0 is deny-all. The owner explicitly accepted this risk.

The earlier soak recorded 274 proposals with `acted:false` against the
propose-only build. That is historical evidence, not the behaviour of this
beta. A later VM proof ran a benign `touch` and a destructive `rm -f` at L1
with the real runner: both executed, `acted:true`, and the destructive marker
was removed. Execution is opt-in through `ASH_AGENT_ENABLED=1`.

## Honest limits observed in the soak

- The non-interactive transcript gap is fixed in PR #10 (`TRAPDEBUG` log and
  `ash-run` with bounded output). The `ash-zsh` fork bypasses that gap natively
  through its C command loop, so it needs no DEBUG trap for command history.
- There were no tools and no command output in the agent loop beyond the new
  bounded capture: `ash-run` attaches at most 4000 characters of redacted,
  policy-checked output to `command_end`.
- No real credential was handled in the soak; fake `ghp_` token strings were
  redacted in stdout and transcript.
- The router is English-only and its honest query recall is 69.88%. It is not
  a general-purpose assistant router.
- Interactive programs stay opaque: start/end events only, no screen bytes.
- Beta is opt-in. Nothing here changes the default shell for any user.

## Verification on this tree

```sh
python3 -m unittest discover -s tests -v
python3 src/e2e_harness.py                 # adversarial fixtures, exits 1 by design
python3 src/e2e_harness.py --clean-only    # green check, exits 0
```

Results on this tree: full suite `Ran 154 tests`, exit `0`; default harness
13 scenarios, 8 unexpected, `secret_leak 0`, exit `1` by design; `--clean-only`
6 scenarios, 0 unexpected, exit `0`. The generated all-fixture report is in
`data/e2e-report.md`.

## Rollback

- Set `ASH_LEVEL=L0` to turn the router off. Every line stays in the shell;
  there is no provider call from that level.
- Unset `ASH_AGENT_ENABLED` (or set it to `0`) to close `ash-ask`, the widget
  and `ash-confirm`. The gate-off path exits 2 and writes no agent event.
- Remove the `source` line from `~/.zshrc` to stop transcript events. For the
  fork, either set `ASH_NATIVE_DISABLED=1` or switch that line back to the
  stock `$ASH_ROOT/zsh/ash.zsh`; do not source both.
- To remove the non-interactive shims, delete the `~/.local/bin/ash-ask` and
  `~/.local/bin/ash-run` symlinks and the `ash.zsh` line that
  `bin/ash-install.sh` appended to `~/.zshenv`. Session files under
  `~/.local/state/ash/sessions` are left in place for inspection.
