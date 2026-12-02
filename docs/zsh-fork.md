# ash: the zsh fork

This repository (`github.com/pankajgarkoti/ash`) is a first-class fork of zsh.
The zsh source tree lives at the repo root (`Src/`, `Test/`, `Doc/`, `configure`,
`configure.ac`, `.preconfig`); the agentic Python loop lives in `src/`. There is
no separate fork repository. Upstream zsh history is preserved as one parent of
the unify merge, and every ash change is a labelled commit on top of it.

## What the fork adds

- native `command_start` / `command_end` capture from the C command loop
  (`Src/ash_native.c`, compiled into `Src/zsh` through `Src/zsh.mdd`),
- an `ash-ask` builtin with the opt-in gate and a bounded wait,
- an `ash-ask` ZLE widget bound to Ctrl-X a,
- an `ash-accept-line` ZLE widget bound to Enter that routes accepted
  natural-language lines to the agent,
- a thin Python execution bridge (`ash/ash_exec_bridge.py`) that calls the
  agent path with the router's JSON decision and runs what it proposes at L1+.

The only keybindings changed are the two above. The fork does not capture
keystrokes or terminal bytes.

## Build

The generated `configure` and `config.h.in` are committed, so a fresh clone
builds without autoconf. Only gcc, make and ncurses development headers are
needed.

```sh
./configure && make
./Src/zsh --version
```

Run it with `./Src/zsh -i`. `sudo make install` is optional.

## Configure

`ASH_ROOT` and `ASH_ZSH_ROOT` both default to this repository
(`$HOME/Desktop/code/ash`). `ASH_ROOT` points at the Python modules in `src/`;
`ASH_ZSH_ROOT` points at the ZLE integration in `ash/`.

```sh
export ASH_AGENT_ENABLED=1   # opt-in gate; omit for observability only
export ASH_LEVEL=L1          # L0 denies all execution
source "$ASH_ZSH_ROOT/ash/ash.zsh"
```

Put provider and model in `~/.ashrc` (see the top-level README). Do not also
source the legacy stock hooks in `zsh/ash.zsh`, or command events will be
duplicated. Set `ASH_NATIVE_DISABLED=1` to keep the stock hooks instead.

## Smoke test

```sh
ASH_SMOKE_FAKE_REPLY=OK ./ash/smoke-test.sh ./Src/zsh
```

The suite uses a temporary transcript dir and session per test, so it never
touches a real transcript. A successful run ends with `ALL_SMOKE_TESTS_PASSED`.

## Rebase onto upstream

```sh
git remote add upstream https://github.com/zsh-users/zsh.git   # once
git fetch upstream
git rebase upstream/master
```

Resolve conflicts in the labelled ash commits in order, then rebuild and re-run
the smoke test. If upstream changed `configure.ac`, regenerate `configure` and
`config.h.in` with autoconf 2.72 and commit that as its own labelled build
commit.

## Status

The agentic loop is Python during this transition. Porting it to pure C with
multiple providers, and embedding the router model in the binary, is the next
phase.
