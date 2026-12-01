# ash zsh fork: full shell integration

The fork at `https://github.com/pankajgarkoti/ash-zsh` is the first-class full
integration for ash. The stock-hook path in `docs/shell.md` remains the
lightweight, opt-in alternative for people who do not want to replace zsh.

The fork adds native C command hooks, the opt-in `ash-ask` builtin and a ZLE
widget bound to `Ctrl-X a`. It does not reroute typed commands and does not
capture keystrokes or terminal bytes.

**Current branch status:** the fork source exists and builds. The default
branch still ends at `b9a5f468` and is reply-only: proposals are display events
and nothing is executed. The autonomous execution work is on
`ash/auto-execute` at `683a569ae`. That branch also builds, but its offline
smoke test currently exits 1 at the L1 widget-display assertion. It is **not**
the fork default and not yet smoke-green. Do not assume execution is present in
a fresh clone of the default branch.

## Provenance

| Item | Commit |
|------|--------|
| Upstream zsh base | `fc0197106219e8faf731178c0063bd6d4b5200b1` (upstream master, 2026-11-29) |
| Fork HEAD (default) | `b9a5f468ef146b124366e3c0ea707f3f7cb3f63c` (reply-only) |
| Execution branch | `ash/auto-execute` at `683a569ae74fd97e5f3b75c134f7ed0f09a715e3` (not the default) |

Upstream history is untouched. Every ash change is a separate, labelled commit
on top of the upstream base: vendored build files, native hooks and builtin,
ZLE widget, docs and smoke tests, and the offline smoke-test tweak. The
execution branch adds three more labelled commits on top of that base: the
bridge and execution mapping, L1 execution and L0 deny smoke cases, and the
danger note in `README.ash.md`.

## Build and install

The generated `configure` and `config.h.in` are committed, so a fresh clone
builds without autoconf. Only gcc, make and ncurses development headers are
needed.

```sh
git clone https://github.com/pankajgarkoti/ash-zsh.git ~/Desktop/code/ash-zsh
cd ~/Desktop/code/ash-zsh
git checkout ash/auto-execute   # only for L1+ execution; not the fork default
./configure
make
./Src/zsh --version          # verify the binary runs
sudo make install            # optional; ./Src/zsh works directly
```

Omit the `git checkout` line to stay on the default reply-only build. To verify
the execution branch offline (currently exits 1 at the L1 display assertion):

```sh
ASH_SMOKE_FAKE_REPLY=OK ./ash/smoke-test.sh ./Src/zsh
```

Then add to `~/.zshrc`, using the fork as the shell for this session:

```sh
export ASH_ROOT="$HOME/Desktop/code/ash"   # agent loop / sink repo
export ASH_ZSH_ROOT="$HOME/Desktop/code/ash-zsh"  # fork bridge (execution branch)
export ASH_AGENT_ENABLED=1                 # opt-in gate; omit to stay observability-only
export ASH_LEVEL=L1                        # execution branch only; L0 denies all
source "$ASH_ZSH_ROOT/ash/ash.zsh"
```

`ASH_ROOT` defaults to `$HOME/Desktop/code/ash` and `ASH_ZSH_ROOT` defaults to
`$HOME/Desktop/code/ash-zsh`. `ASH_LEVEL` is read by the execution branch's
bridge. Do not also source the stock
`$ASH_ROOT/zsh/ash.zsh` in the fork, or command events will be duplicated. To
keep stock hooks instead, set `ASH_NATIVE_DISABLED=1`; that suppresses native
command events without disabling the builtin.

## Ctrl-X a binding

`ash/ash.zsh` registers `ash-ask-widget` and binds it with
`bindkey "$ASH_ASK_KEY" ash-ask-widget`. The default key is `^Xa`
(`Ctrl-X a`). Set `ASH_ASK_KEY` before sourcing to override it, for example
`export ASH_ASK_KEY='^X^A'`. Check with `bindkey '^Xa'` in an interactive shell.

Pressing `Ctrl-X a` opens a minibuffer prompt `ash> `, runs one bounded agent
turn, and shows the result in the minibuffer with `zle -M`. On the default
reply-only branch that result is the text reply. On `ash/auto-execute` it is
the executed command and its outcome, or the denial at L0. Nothing is inserted
into the command line. On the reply-only branch the reply is available as
`$ASH_REPLY` and, after a widget run, `$ASH_LAST_REPLY`; the execution branch
also sets `$ASH_EXEC_STATUS`, `$ASH_EXEC_EXIT`, `$ASH_EXEC_COMMAND`,
`$ASH_EXEC_OUTPUT` and `$ASH_EXEC_REASON`.

Scripted callers can pass the query directly:

```sh
./Src/zsh -fc 'source ./ash/ash.zsh; ash-ask-widget "? Reply with exactly: reply: OK"'
```

## ASH_AGENT_ENABLED gate

`ASH_AGENT_ENABLED` must be `1`, `true` or `yes` before any provider process is
started. With it unset or off, `ash-ask` exits `2` and writes no agent event.
The gate is checked by the builtin before the bounded wait
(`ASH_ASK_TIMEOUT`, default 45 seconds, maximum 600). The agent entry points
are only the `ash-ask` builtin and the `^Xa` widget; no typed command is routed
to the agent by the fork. This gate is the only human step: on the execution
branch, once it is on, admitted proposals run without further confirmation.

Other settings: `ASH_ROOT`, `ASH_ZSH_ROOT`, `ASH_SESSION` (default
`ash-YYYYMMDD-pid`, also exposed as a shell parameter), `ASH_TRANSCRIPT_DIR`
(`~/.local/state/ash/sessions`), `ASH_LEVEL` (default `L1`),
`ASH_AGENT_MODEL`, `ASH_ASK_KEY` and `ASH_NATIVE_DISABLED`.

## Execution branch (`ash/auto-execute`)

This branch is not the fork default. It adds `ash/ash_exec_bridge.py`, which
makes one ash agent turn through `ash_shell.py`, reads the `ash_propose`
decision from `ash_policy.py` and executes the exact command from the agent's
0600 pending side-car when the decision is `allow` or `confirm` at L1, L2 or L3.
`deny` and L0 block execution. Policy is never reimplemented in C. Execution
events are appended through `ash_sink.py`, and displayed and logged text is
redacted by ash's own redactor.

This is full autonomous execution authority, including destructive and outward
commands, with no confirmation step. The owner accepted the risk on 1 Dec 2026.
The current ash beta has the same authority; see `docs/agent-loop.md` in the ash
repo. The branch builds with `./configure && make`. Its smoke test covers the
native event pair, redaction, the gate-off path, a benign L1 execution and an
L0 denial, but the L1 display assertion currently fails with exit 1: the widget
output uses `[ash executed] ...` while the test greps for `ash: executed`. The
benign scratch marker is created, so execution itself is exercised. Until that
is fixed, do not claim a green smoke run:

```sh
ASH_SMOKE_FAKE_REPLY=OK ./ash/smoke-test.sh ./Src/zsh   # currently exits 1
```

## Native event schema

`Src/ash_native.c` calls the same `ash/src/ash_sink.py` CLI the stock hooks use.
The sink owns redaction, session naming, locking and the JSONL format; the fork
does not reimplement them and does not compute router decisions. Native capture
works in interactive shells and `zsh -c` without `preexec`/`precmd` functions.

Events are written to
`$ASH_TRANSCRIPT_DIR/<session>.jsonl`, one JSON object per line:

- `command_start`: `ts`, `cwd`, `session`, `text` (redacted command text).
- `command_end`: the same fields plus `exit_code` (integer) and `duration_ms`
  (integer).

The smoke test asserts that `password=[REDACTED]` is present in both event
texts, that the raw secret is absent from every row, and that the session name
matches. Router decisions, when present on the stock path, are in the `router`
field; the fork emits the command pair only.

## Smoke test

```sh
./ash/smoke-test.sh ~/Desktop/code/ash-zsh/Src/zsh
```

The script uses a temporary `ASH_TRANSCRIPT_DIR` and a temporary session per
test, so it never touches a real transcript. It checks the native event pair
and redaction, invokes the widget with a provider reply, and checks that the
gate-off path makes no agent call. On `ash/auto-execute` it also checks a benign
L1 execution and an L0 denial using scratch files in that temporary directory;
both cases use offline fake replies. For an offline run:

```sh
ASH_SMOKE_FAKE_REPLY=OK ./ash/smoke-test.sh ~/Desktop/code/ash-zsh/Src/zsh
```

A successful run ends with `ALL_SMOKE_TESTS_PASSED`.

## Rebase onto upstream

```sh
git remote add upstream https://github.com/zsh-users/zsh.git   # once
git fetch upstream
git rebase upstream/master
```

Resolve conflicts in the labelled ash commits in order: vendored `configure`,
native hooks and `ash-ask` builtin, ZLE widget, docs and smoke tests, the build
commit that stops `make` from regenerating `configure`, then, on
`ash/auto-execute`, the bridge and execution mapping, the L1 execution and L0
deny smoke cases, and the execution authority note in `README.ash.md`. Then
re-run the build and smoke test:

```sh
./configure && make && ./ash/smoke-test.sh ./Src/zsh
```

If upstream changed `configure.ac`, regenerate `configure` and `config.h.in`
with autoconf 2.72 and commit that as its own labelled build commit.
