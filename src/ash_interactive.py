#!/usr/bin/env python3
"""Opaque-session handling for interactive programs.

Interactive programs (editors, ssh, REPLs, pagers, monitors, multiplexers) own
the terminal while they run. This module detects them from an accepted shell
line or from a phase-1 transcript event, and tracks the open ones in a bounded
registry so commands seen while a program is opaque are marked as nested.

Only ``interactive_start`` and ``interactive_end`` events are produced for such
programs. There is no output capture, no byte stream and no screen parsing.
Neither the events nor the agent-facing prompt ever carry terminal bytes.
"""
import datetime as dt
import hashlib
import json
import os
import re
import shlex
from dataclasses import dataclass
from pathlib import Path

from redact import clean_and_redact, clean_line

INTERACTIVE_START = "interactive_start"
INTERACTIVE_END = "interactive_end"
INTERACTIVE_KINDS = (INTERACTIVE_START, INTERACTIVE_END)

# Anything that could hold a screen dump or a raw stream. None of these keys is
# allowed on an interactive event, even if a caller supplies the value.
BYTE_FIELDS = frozenset({
    "text", "output", "stdout", "stderr", "out", "err", "bytes", "raw",
    "screen", "buffer", "terminal", "pty", "capture", "chunk",
})

MAX_OPAQUE_SESSIONS = 32       # hard cap on the registry, on disk too
MAX_CWD_CHARS = 500
MAX_PROGRAM_CHARS = 64
MAX_KEY_CHARS = 80

_ENV_ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")

_EDITORS = frozenset({
    "vi", "vim", "nvim", "emacs", "emacsclient", "nano", "micro", "joe", "ed",
    "kak", "helix", "hx",
})
_PAGERS = frozenset({"less", "more", "most", "man", "info", "w3m", "links"})
_MONITORS = frozenset({"htop", "top", "btop", "atop", "glances", "watch", "nmon"})
_REMOTE = frozenset({"ssh", "mosh", "telnet", "rlogin"})
_ALWAYS = _EDITORS | _PAGERS | _MONITORS | _REMOTE | frozenset({"byobu"})

_REPLS = frozenset({
    "python", "python3", "node", "ruby", "irb", "php", "lua", "julia", "perl",
    "psql", "mysql", "sqlite3", "redis-cli", "mongo", "mongosh", "gdb",
    "lldb", "R", "bash", "zsh", "fish", "sh", "dash", "ksh",
})
# Flags after which the next token is a value, not a script.
_VALUE_FLAGS = frozenset({
    "-W", "-X", "-I", "-D", "-d", "-o", "-u", "-l", "-U", "-h", "-P", "-L",
})
# Flags that supply a script/module/eval and therefore mean "not a REPL".
_SCRIPT_FLAGS = frozenset({
    "-c", "-e", "-r", "-p", "-m", "-f", "--eval", "--command", "--module",
})

_WRAPPERS = frozenset({
    "sudo", "env", "command", "nohup", "nice", "time", "exec", "builtin",
    "stdbuf", "setsid",
})
_WRAPPER_VALUE_FLAGS = frozenset({"-u", "-g", "-p", "-h", "-C", "-D", "-r", "-t"})

_SSH_VALUE_FLAGS = frozenset({
    "-i", "-p", "-o", "-L", "-R", "-D", "-J", "-b", "-c", "-F", "-l", "-m",
    "-w", "-W", "-B", "-E", "-S", "-P",
})


@dataclass(frozen=True)
class InteractiveProgram:
    """A detected interactive program: safe name plus a coarse kind."""

    name: str
    kind: str


@dataclass
class OpaqueEntry:
    """One open opaque session. Stores no command output and no bytes."""

    key: str
    program: str
    program_kind: str
    cwd: str
    started: str
    command_hash: str = ""
    nested: bool = False

    def to_dict(self):
        return {
            "key": self.key,
            "program": self.program,
            "program_kind": self.program_kind,
            "cwd": self.cwd,
            "started": self.started,
            "command_hash": self.command_hash,
            "nested": self.nested,
        }

    @classmethod
    def from_dict(cls, raw):
        if not isinstance(raw, dict):
            raise ValueError("bad opaque entry")
        return cls(
            key=str(raw.get("key", ""))[:MAX_KEY_CHARS],
            program=str(raw.get("program", "program"))[:MAX_PROGRAM_CHARS],
            program_kind=str(raw.get("program_kind", "unknown"))[:32],
            cwd=str(raw.get("cwd", ""))[:MAX_CWD_CHARS],
            started=str(raw.get("started", ""))[:60],
            command_hash=str(raw.get("command_hash", ""))[:32],
            nested=bool(raw.get("nested", False)),
        )


class OpaqueRegistry:
    """Bounded LIFO stack of programs that currently own the terminal.

    Nested programs push a new entry; the matching ``command_end`` pops it.
    The oldest entry is evicted once ``max_entries`` is exceeded, so neither
    memory nor the on-disk copy can grow without limit.
    """

    def __init__(self, entries=None, max_entries=MAX_OPAQUE_SESSIONS):
        try:
            cap = int(max_entries)
        except (TypeError, ValueError):
            cap = MAX_OPAQUE_SESSIONS
        self.max_entries = cap if cap > 0 else MAX_OPAQUE_SESSIONS
        self.entries = []
        for raw in entries or []:
            try:
                self.entries.append(OpaqueEntry.from_dict(raw))
            except (TypeError, ValueError):
                continue
        self._trim()

    def _trim(self):
        while len(self.entries) > self.max_entries:
            self.entries.pop(0)

    @property
    def is_opaque(self):
        return bool(self.entries)

    def peek(self):
        return self.entries[-1] if self.entries else None

    def begin(self, key, program, cwd, started, command_hash="", nested=False,
              program_kind="unknown"):
        entry = OpaqueEntry(
            key=str(key)[:MAX_KEY_CHARS],
            program=str(program)[:MAX_PROGRAM_CHARS],
            program_kind=str(program_kind)[:32],
            cwd=str(cwd)[:MAX_CWD_CHARS],
            started=str(started)[:60],
            command_hash=str(command_hash)[:32],
            nested=bool(nested),
        )
        self.entries.append(entry)
        self._trim()
        return entry

    def finish(self, command_hash=None):
        """Close the newest matching entry, or the newest one if no hash given."""
        for i in range(len(self.entries) - 1, -1, -1):
            entry = self.entries[i]
            if command_hash is None or not entry.command_hash or \
                    entry.command_hash == command_hash:
                self.entries.pop(i)
                return entry
        return None

    def to_dict(self):
        return {
            "max_entries": self.max_entries,
            "entries": [e.to_dict() for e in self.entries],
        }

    def __len__(self):
        return len(self.entries)


def _safe(value, limit):
    """Strip terminal control bytes and redact before anything is recorded."""
    return clean_and_redact(str(value))[:limit]


def _stamp(value):
    if isinstance(value, str) and value.strip():
        return value.strip()[:60]
    return dt.datetime.now().astimezone().isoformat(timespec="milliseconds")


def command_fingerprint(command):
    """Short hash so a command_end can be matched to its open start event."""
    raw = clean_line(str(command)).encode("utf-8", "replace")
    return hashlib.sha256(raw).hexdigest()[:16]


def assert_no_terminal_bytes(event):
    """Fail closed if an interactive event carries a byte-bearing field."""
    bad = BYTE_FIELDS.intersection(event)
    if bad:
        raise ValueError(
            "interactive event must not carry terminal data: "
            + ", ".join(sorted(bad)))
    return event


def start_event(program, cwd, session, started=None, nested=False):
    """Build an interactive_start event. No text, output or stream is accepted."""
    ts = _stamp(started)
    event = {
        "ts": ts,
        "kind": INTERACTIVE_START,
        "cwd": _safe(cwd, MAX_CWD_CHARS),
        "session": _safe(session, MAX_KEY_CHARS),
        "program": _safe(program.name, MAX_PROGRAM_CHARS),
        "program_kind": _safe(program.kind, 32),
        "started": ts,
    }
    if nested:
        event["nested"] = True
    return assert_no_terminal_bytes(event)


def end_event(program, cwd, session, ended=None, started=None, nested=False):
    """Build an interactive_end event. No text, output or stream is accepted."""
    end = _stamp(ended)
    event = {
        "ts": end,
        "kind": INTERACTIVE_END,
        "cwd": _safe(cwd, MAX_CWD_CHARS),
        "session": _safe(session, MAX_KEY_CHARS),
        "program": _safe(program.name, MAX_PROGRAM_CHARS),
        "program_kind": _safe(program.kind, 32),
        "ended": end,
    }
    if started:
        begin = _stamp(started)
        event["started"] = begin
        try:
            delta = dt.datetime.fromisoformat(end) - dt.datetime.fromisoformat(begin)
            event["duration_ms"] = max(0, int(delta.total_seconds() * 1000))
        except ValueError:
            pass
    if nested:
        event["nested"] = True
    return assert_no_terminal_bytes(event)


def registry_path(session):
    """Per-session, hidden sidecar file holding only opaque-session metadata."""
    base = Path(os.environ.get(
        "ASH_TRANSCRIPT_DIR", str(Path.home() / ".local/state/ash/sessions")))
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", str(session))[:MAX_KEY_CHARS] \
        or "ash-default"
    return base / f".ash-opaque-{safe}.json"


def load_registry(session, path=None):
    path = Path(path) if path is not None else registry_path(session)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return OpaqueRegistry()
    if not isinstance(data, dict):
        return OpaqueRegistry()
    return OpaqueRegistry(data.get("entries"),
                          data.get("max_entries", MAX_OPAQUE_SESSIONS))


def save_registry(session, registry, path=None):
    """Atomically rewrite the registry; bounded by the registry's own cap."""
    path = Path(path) if path is not None else registry_path(session)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(registry.to_dict(), ensure_ascii=False),
                   encoding="utf-8")
    tmp.replace(path)


def _tokens(command):
    text = clean_line(str(command))
    try:
        return shlex.split(text)
    except ValueError:
        return text.split()


def _base(token):
    return Path(token).name


def _repl_is_interactive(args):
    """Conservative: no args (or -i) means a REPL; a script argument does not."""
    if not args:
        return True
    if "-i" in args or "--interactive" in args:
        return True
    i = 0
    while i < len(args):
        arg = args[i]
        if arg in _SCRIPT_FLAGS:
            return False
        if arg.startswith("-"):
            i += 1
            if arg in _VALUE_FLAGS and i < len(args):
                i += 1
            continue
        return False
    return True


def _ssh_is_interactive(args):
    """ssh is opaque unless the line supplies a remote command to run."""
    i = 0
    while i < len(args):
        arg = args[i]
        if arg.startswith("-"):
            i += 1
            if arg in _SSH_VALUE_FLAGS and i < len(args):
                i += 1
            continue
        i += 1                      # the host
        return i >= len(args)       # anything after the host is a command
    return True


def detect_interactive(command):
    """Return an InteractiveProgram when an accepted line opens a TUI.

    Wrappers such as ``sudo``/``env`` and leading assignments are skipped.
    Uncertain cases are treated as non-interactive on purpose: a false negative
    only loses an opacity marker, while a false positive would hide real work.
    """
    tokens = _tokens(command)
    if not tokens:
        return None
    i = 0
    while i < len(tokens) and _ENV_ASSIGN.match(tokens[i]):
        i += 1
    while i < len(tokens) and _base(tokens[i]) in _WRAPPERS:
        i += 1
        while i < len(tokens) and tokens[i].startswith("-"):
            flag = tokens[i]
            i += 1
            if flag in _WRAPPER_VALUE_FLAGS and i < len(tokens):
                i += 1
        while i < len(tokens) and _ENV_ASSIGN.match(tokens[i]):
            i += 1
    if i >= len(tokens):
        return None

    program = _base(tokens[i])
    args = tokens[i + 1:]

    if program in _EDITORS:
        return InteractiveProgram(program, "editor")
    if program in _PAGERS:
        return InteractiveProgram(program, "pager")
    if program in _MONITORS:
        return InteractiveProgram(program, "monitor")
    if program in _REMOTE:
        if program == "ssh" and not _ssh_is_interactive(args):
            return None
        return InteractiveProgram(program, "remote")
    if program == "byobu":
        return InteractiveProgram(program, "multiplexer")
    if program == "tmux":
        if not args or args[0] in ("new", "new-session", "attach", "a",
                                   "attach-session"):
            return InteractiveProgram(program, "multiplexer")
        return None
    if program == "screen":
        if not args or args[0] in ("-r", "-R", "-RR", "-x", "-X", "-S", "-D"):
            return InteractiveProgram(program, "multiplexer")
        return None
    if program in _REPLS and _repl_is_interactive(args):
        return InteractiveProgram(program, "repl")
    return None


def detect_from_event(event):
    """Detect an interactive command from a phase-1 transcript event.

    Already-interactive events are left alone; only command-shaped events with
    a ``text`` field are inspected.
    """
    if not isinstance(event, dict):
        return None
    if event.get("kind") in INTERACTIVE_KINDS:
        return None
    text = event.get("text")
    if not isinstance(text, str) or not text.strip():
        return None
    return detect_interactive(text)


def is_interactive_event(event):
    return isinstance(event, dict) and event.get("kind") in INTERACTIVE_KINDS


def prompt_line(event, turn_no, session=None):
    """The only agent-facing rendering of an interactive event.

    It states that the program started or finished, with its cwd and
    timestamps. It never emits ``text``, ``output`` or any terminal bytes.
    """
    if not is_interactive_event(event):
        raise ValueError("not an interactive event")
    assert_no_terminal_bytes(event)
    cwd = _safe(event.get("cwd", ""), MAX_CWD_CHARS)
    program = _safe(event.get("program", "program"), MAX_PROGRAM_CHARS)
    started = _safe(event.get("started", event.get("ts", "")), 60)
    ended = _safe(event.get("ended", event.get("ts", "")), 60)
    nested = " [nested inside another opaque program]" if event.get("nested") else ""
    if event["kind"] == INTERACTIVE_START:
        return (f"TURN {turn_no}: interactive program started{nested}"
                f" | program={program} | cwd={cwd} | started={started}")
    return (f"TURN {turn_no}: interactive program finished{nested}"
            f" | program={program} | cwd={cwd}"
            f" | started={started} | ended={ended}")
