# ash zsh fork

This is a fork of upstream zsh with native ash integration. Upstream history is
untouched; every ash change is a separate, labelled commit on top of:

```
fc0197106219e8faf731178c0063bd6d4b5200b1  (upstream master, 2026-11-29)
```

The fork adds three things and nothing else:

1. native `command_start` / `command_end` capture from the C command loop,
2. an `ash-ask` builtin with the ash opt-in gate and a bounded wait,
3. an `ash-ask` ZLE widget bound to **Ctrl-X a** (`^Xa`).

It does **not** reroute typed commands, run proposals, capture keystrokes, or
change upstream keybindings other than the one documented below.

## Build and install

The generated `configure` and `config.h.in` are committed so a fresh clone
builds without autoconf. If you change `configure.ac`, regenerate them with
`autoconf && autoheader` (autoconf 2.72 was used here).

```sh
git clone https://github.com/pankajgarkoti/ash-zsh.git
cd ash-zsh
./configure
make
./Src/zsh --version          # verify the binary runs
sudo make install            # optional; or use ./Src/zsh directly
```

Only gcc, make and ncurses development headers are needed. No system package
was installed to build this fork.

Then, in `~/.zshrc`:

```sh
export ASH_ROOT="$HOME/Desktop/code/ash"   # the ash agent loop / sink repo
export ASH_AGENT_ENABLED=1                 # opt-in gate; omit to stay observability-only
source "$HOME/Desktop/code/ash-zsh/ash/ash.zsh"
```

`ASH_ROOT` defaults to `$HOME/Desktop/code/ash`. If it is missing, native
capture still works only if that path exists; the agent call will report an
error rather than falling back to another implementation.

## Keybinding

| Key | Widget | Behaviour |
|-----|--------|-----------|
| `Ctrl-X a` | `ash-ask-widget` | minibuffer prompt `ash> `, one bounded agent turn, reply shown in the minibuffer |

Override with `ASH_ASK_KEY` before sourcing, for example
`export ASH_ASK_KEY='^X^A'`. `bindkey '^Xa'` shows the binding in an
interactive shell. The widget never inserts agent text into the command line;
the reply is available as `$ASH_REPLY` and, after a widget run,
`$ASH_LAST_REPLY`.

Non-interactive/scripted callers can pass the query directly:

```sh
./Src/zsh -fc 'source ./ash/ash.zsh; ash-ask-widget "? Reply with exactly: reply: OK"'
```

## Differences from upstream zsh

- `Src/ash_native.c` is compiled into the main binary (`Src/zsh.mdd`). It
  calls `ash_sink.py` at the C level from `loop()` (`Src/init.c`) and from
  `execstring()` (`Src/exec.c`), so interactive shells and `zsh -c` both emit
  a `command_start` / `command_end` pair with no `preexec` / `precmd` function
  installed. Router decisions are not computed by the fork; the event schema,
  session name, locking and redaction come from `ash/src/ash_sink.py`.
- `Src/builtin.c` registers `ash-ask` (alias `ash_ask`). It checks
  `ASH_AGENT_ENABLED`, waits at most `ASH_ASK_TIMEOUT` seconds (default 45,
  max 600), and sets `ASH_REPLY` from the tagged `ash_reply` line. It never
  executes a proposal.
- `Src/init.c` sets the shell parameter `ASH_SESSION` to the same name the
  sink uses (`ASH_SESSION` env or `ash-YYYYMMDD-pid`), so a prompt can show it.
- `ash/ash.zsh` defines and binds the ZLE widget. Set `ASH_NATIVE_DISABLED=1`
  to suppress native command events without disabling the builtin.

Everything else, including the normal `preexec` / `precmd` hooks, is upstream
zsh behaviour. Do not also source the stock `ash/zsh/ash.zsh` from the separate
ash repo in this fork, or you will get duplicate command events. If you want
the stock shell hooks instead, set `ASH_NATIVE_DISABLED=1`.

## Environment

| Variable | Default | Used by |
|----------|---------|---------|
| `ASH_ROOT` | `$HOME/Desktop/code/ash` | sink / agent Python paths |
| `ASH_SESSION` | `ash-YYYYMMDD-pid` | sink filename and event `session` |
| `ASH_TRANSCRIPT_DIR` | `~/.local/state/ash/sessions` | ash sink (unchanged) |
| `ASH_AGENT_ENABLED` | unset/off | opt-in gate for the agent call |
| `ASH_LEVEL` | `L1` | ash policy level passed to the agent loop |
| `ASH_AGENT_MODEL` | ash default | provider model; set to your paid model if needed |
| `ASH_ASK_TIMEOUT` | `45` | bounded widget/builtin wait |
| `ASH_ASK_KEY` | `^Xa` | ZLE key sequence |
| `ASH_NATIVE_DISABLED` | unset | suppress native command events |

## Safety rules

- Shell is the default. A command is never rerouted to the agent. The only
  agent entry points are the explicit `ash-ask` builtin and the `^Xa` widget.
- The gate `ASH_AGENT_ENABLED=1` is checked before any provider process is
  started. With it off, `ash-ask` exits 2 and writes no agent event.
- Redaction is owned by `ash/src/redact.py` via `ash_sink.py`; the fork does
  not duplicate it. The fork does not capture keystrokes or terminal bytes.
- The agent is reply-only in this integration. Proposals are policy events in
  the ash loop and are never executed or inserted by the ZLE widget.
- No owner browser tabs, credentials, personal messages or system package
  installation are used by the fork or its tests.

## Smoke tests

```sh
./ash/smoke-test.sh /path/to/ash-zsh/Src/zsh
```

The script uses a temporary `ASH_TRANSCRIPT_DIR`, checks the native event pair
and redaction, invokes the widget with a real provider reply (paid Go is
honoured via `ASH_AGENT_MODEL`), and checks that the gate-off path makes no
agent call. Set `ASH_SMOKE_FAKE_REPLY` to run the agent assertions offline.

## Upgrade / rebase

```sh
git remote add upstream https://github.com/zsh-users/zsh.git   # once
git fetch upstream
git rebase upstream/master
```

Resolve conflicts in the labelled ash commits (`build: vendored configure`,
`native hooks and ash-ask builtin`, `ZLE widget`, `docs and smoke tests`,
`build: no autoconf from make`) in order, then re-run:

```sh
./configure && make && ./ash/smoke-test.sh ./Src/zsh
```

If upstream changed `configure.ac`, regenerate `configure` and `config.h.in`
with autoconf 2.72 and commit that as its own labelled build commit.
