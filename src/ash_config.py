#!/usr/bin/env python3
"""ash configuration: the .ashrc contract and the configured providers.

`.ashrc` is a small zsh-syntax file of ``ash_*`` builtin-style lines. ash reads
it directly (nothing is executed); the same lines will later work as real zsh
builtins in the fork, so the file stays valid shell config.

Search order, later entries overriding earlier ones:

1. ``~/.ashrc`` — user defaults;
2. ``./.ashrc`` — project-local overrides, merged on top;
3. ``ASH_*`` environment variables — explicit, bounded overrides;
4. built-in defaults — provider ``opencode``, model ``opencode-go/glm-5.3#high``,
   one turn, level L1.

``ASH_RC=/path/to/file`` replaces the discovery with that one file.

Recognised ``ash_*`` lines: ``ash_provider``, ``ash_model``, ``ash_turns``,
``ash_level`` and ``ash_debug`` (on/off; also ``ASH_DEBUG=1``). Debug mode is
OFF by default: the pane shows only the query's result, never internal tags.

Official providers:

- ``opencode`` (default): direct HTTPS calls to the opencode-go endpoint using
  the stored opencode credential. First-class and documented, not a fallback.
- ``cli``: the ``opencode run`` wrapper, explicit opt-in only.

No value from .ashrc or the environment is ever printed with a secret; errors
carry names, not credentials.
"""
import os
import re
from pathlib import Path

PROVIDER_OPENCODE = "opencode"
PROVIDER_CLI = "cli"
DEFAULT_PROVIDER = PROVIDER_OPENCODE
DEFAULT_MODEL_SPEC = "opencode-go/glm-5.3#high"
DEFAULT_TURNS = 1
DEFAULT_LEVEL = "L1"

# Accepted spellings -> canonical provider name. "direct" stays as an alias so
# configs written against the earlier internal name keep working.
_PROVIDER_ALIASES = {
    "opencode": PROVIDER_OPENCODE,
    "direct": PROVIDER_OPENCODE,
    "cli": PROVIDER_CLI,
    "wrapper": PROVIDER_CLI,
    "opencode-cli": PROVIDER_CLI,
}

_LEVELS = ("L0", "L1", "L2", "L3")

_LINE = re.compile(
    r"^\s*ash_(provider|model|turns|level|debug)\s+(.+?)\s*$",
    re.IGNORECASE)


class ConfigError(RuntimeError):
    """An invalid .ashrc or provider setting. Never carries a credential."""



def project_rc_path():
    return Path.cwd() / ".ashrc"


def user_rc_path():
    return Path(os.environ.get("ASH_USER_RC",
                               str(Path.home() / ".ashrc")))


def rc_paths():
    """The .ashrc files to merge, user first so the project file wins."""
    explicit = os.environ.get("ASH_RC", "").strip()
    if explicit:
        return [Path(explicit)]
    return [user_rc_path(), project_rc_path()]


def parse_rc(text):
    """Parse one .ashrc body into {provider, model, turns, level, debug}.

    Only ``ash_*`` lines are recognised; comments, blanks and anything else
    are ignored, so a project's real zsh config can carry the same file.
    Quoted values keep every character (a model spec like
    ``opencode-go/glm-5.3#high`` must survive); a bare value is the first
    whitespace-delimited word, so a trailing ``# comment`` is dropped. Within
    one file the last assignment of a key wins.
    """
    values = {}
    for raw_line in str(text or "").splitlines():
        match = _LINE.match(raw_line)
        if not match:
            continue
        key = match.group(1).lower()
        raw = match.group(2).strip()
        if raw[:1] in ("'", '"'):
            inner = raw[1:]
            end = inner.find(raw[0])
            value = inner if end < 0 else inner[:end]
        else:
            parts = raw.split()
            value = parts[0] if parts else ""
        value = value.strip()
        if value:
            values[key] = value
        else:
            values.pop(key, None)
    return values


def load_rc():
    """Merged .ashrc settings: user file first, project file overrides."""
    merged = {}
    for path in rc_paths():
        try:
            if not path.is_file():
                continue
            merged.update(parse_rc(path.read_text(encoding="utf-8",
                                                 errors="replace")))
        except OSError:
            continue                 # an unreadable rc is skipped, not fatal
    return merged


def _bounded_int(value, name):
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError) as exc:
        raise ConfigError("%s must be an integer, got %r" % (name, value)
                         ) from exc
    if number < 1:
        raise ConfigError("%s must be >= 1" % name)
    return number


def provider_name(explicit=None):
    """Resolve the configured provider name, bounded to the official set."""
    raw = explicit
    if raw is None:
        env = (os.environ.get("ASH_PROVIDER_MODE")
               or os.environ.get("ASH_PROVIDER") or "").strip()
        raw = env or load_rc().get("provider") or DEFAULT_PROVIDER
    name = _PROVIDER_ALIASES.get(str(raw).strip().lower())
    if name is None:
        raise ConfigError("unknown ash provider %r; expected 'opencode' "
                          "or 'cli'" % (str(raw).strip(),))
    return name


def model_spec(explicit=None):
    """Resolve the model spec: explicit arg > ASH_AGENT_MODEL > .ashrc."""
    if explicit is not None and str(explicit).strip():
        return str(explicit).strip()
    env = (os.environ.get("ASH_AGENT_MODEL") or "").strip()
    if env:
        return env
    rc = load_rc().get("model")
    if rc:
        return rc
    return DEFAULT_MODEL_SPEC


def rc_turns():
    """The .ashrc turn bound, or None when unset (bounded by the agent loop)."""
    raw = load_rc().get("turns")
    if raw is None:
        return None
    return _bounded_int(raw, "ash_turns")


def rc_level():
    """The .ashrc intervention level, or None when unset."""
    raw = load_rc().get("level")
    if raw is None:
        return None
    level = str(raw).strip().upper()
    if level in ("0", "1", "2", "3"):
        level = "L" + level
    if level not in _LEVELS:
        raise ConfigError("unknown ash level %r; expected L0..L3" % raw)
    return level


_TRUTHY = ("1", "on", "true", "yes")
_FALSY = ("0", "off", "false", "no", "")


def debug_enabled(explicit=None):
    """Debug mode: ASH_DEBUG env, then .ashrc ``ash_debug``, default OFF.

    Normal mode hides every internal tag from the user; debug mode exposes
    turns, reasons, exit codes and an audit summary for diagnosis.
    """
    raw = explicit
    if raw is None:
        env = os.environ.get("ASH_DEBUG")
        if env is not None and env != "":
            raw = env
        else:
            raw = load_rc().get("debug")
    if raw is None:
        return False
    text = str(raw).strip().lower()
    if text in _TRUTHY:
        return True
    if text in _FALSY:
        return False
    raise ConfigError("ash_debug expects on/off, got %r" % str(raw).strip())

