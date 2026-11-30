# Opaque interactive sessions

Interactive programs own the terminal. While one is running, what is on the
screen is that program's private UI, not shell output. ash marks those windows
opaque and records only the fact that the program started and finished.

This branch does not capture output, read the tty, parse a screen, or store a
byte stream. It adds no router change and no policy gate.

## What is detected

`src/ash_interactive.py:detect_interactive()` inspects an accepted line;
`detect_from_event()` inspects a phase-1 transcript event with a `text` field.

- Editors: `vi`, `vim`, `nvim`, `emacs`, `nano`, `micro`, `helix`, ...
- Remote: `ssh`, `mosh`, `telnet`, `rlogin`
- REPLs: `python`/`python3`, `node`, `ruby`, `irb`, `php`, `lua`, `psql`,
  `sqlite3`, `redis-cli`, `bash`, `zsh`, `fish`, ... but only when invoked
  without a script. `python3 app.py`, `node -e '...'` and `bash -c '...'` stay
  ordinary commands.
- Pagers: `less`, `more`, `most`, `man`, `info`
- Monitors: `htop`, `top`, `btop`, `atop`, `glances`, `watch`, `nmon`
- Multiplexers: `tmux new`/`tmux attach`, `screen -r`/`screen -S`, `byobu`

Leading assignments and wrappers are skipped, so `FOO=bar sudo -u alice vim`
is detected as `vim`. `ssh host uptime` is not opaque because it runs a remote
command and exits. Detection is deliberately conservative: when unsure, the
line stays non-interactive. A false negative only loses an opacity marker; a
false positive would hide real work.

## Events

A detected program produces exactly two event kinds, nothing else:

- `interactive_start` — `ts`, `kind`, `cwd`, `session`, `program`,
  `program_kind`, `started`
- `interactive_end` — `ts`, `kind`, `cwd`, `session`, `program`,
  `program_kind`, `ended`, plus `started` and `duration_ms` when available

There is no `text`, `output`, `stdout`, `stderr`, `screen`, `raw`, `buffer` or
byte field. `assert_no_terminal_bytes()` fails closed if a byte-bearing key is
added to either event. A direct sink call with `--kind interactive_start` takes
`--program` only and ignores `--text`.

The zsh hooks are unchanged: `preexec` still hands the accepted line to
`ash_sink.py`, which decides whether it opens an opaque session.

## Bounded registry and nested commands

`OpaqueRegistry` is a LIFO stack of programs that currently own the terminal,
capped at 32 entries. It is persisted as a hidden sidecar
`.ash-opaque-<session>.json` beside the transcript and rewritten atomically on
every change. The file holds only program names, kinds, cwd, timestamps and a
short command hash, never output. The oldest entry is evicted at the cap, so
neither memory nor disk can grow without limit.

- A nested interactive program pushes its own entry and its events carry
  `nested: true`.
- An ordinary command accepted inside an opaque window is still recorded as a
  `command_start` / `command_end`, but marked `nested: true` with
  `opaque_program` set to the owning program, so it cannot be mistaken for
  top-level output.
- A `command_end` closes an opaque entry only when the command fingerprint
  matches its `command_start`. An inner `ls` therefore cannot end an outer
  `vim` or `bash`.

## Agent-facing prompt

`src/ash_agent.py` delegates interactive events to
`ash_interactive.prompt_line()`, which renders only start/finish, program,
cwd and timestamps:

```
TURN 4: interactive program started | program=vim | cwd=/home/me | started=2026-12-01T10:00:00+05:30
TURN 5: interactive program finished | program=vim | cwd=/home/me | started=... | ended=...
```

Nested events say `nested inside another opaque program`. Nested command
lines say `nested_in=<program>`. The prompt header states that interactive
programs are opaque and that no screen bytes are captured or shown. No
terminal bytes enter the transcript or the prompt.

## Verify

```sh
python3 -m unittest tests.test_ash_interactive -v
python3 -m unittest discover -s tests -v
zsh -n zsh/ash.zsh
```
