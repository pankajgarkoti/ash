#!/usr/bin/env python3
"""Direct HTTP provider client for opencode-go models, e.g. GLM 5.3 high.

`opencode run` wraps the model in a coding-agent harness whose own system
prompt competes with ash's protocol: the model answers as "an OpenCode
assistant" and refuses the ash identity. This module talks to the provider's
OpenAI-compatible endpoint directly, so ash's protocol instructions are the
system message and the transcript lines are plain user data.

Auth is read at call time from the opencode credential store (SQLite, 0600) or
from OPENCODE_API_KEY. The key is never printed, logged, or stored in any
transcript; it exists only in the Authorization header of one request.
"""
import json
import os
import re
import sqlite3
import stat
import urllib.error
import urllib.request
import uuid

import ash_config

# Patch point for tests: keeps stubs out of the real urllib namespace.
_urlopen = urllib.request.urlopen


PROVIDER_ID = "opencode-go"
# The default model spec lives in ash_config (the .ashrc contract) so config
# parsing and the direct client share one source of truth.
DEFAULT_MODEL_SPEC = ash_config.DEFAULT_MODEL_SPEC
DEFAULT_BASE_URL = "https://opencode.ai/inference/go/openai/v1"
DEFAULT_TIMEOUT = 120
MAX_ERROR_CHARS = 300


# ash's own identity and protocol. This is the system message, so it is an
# instruction; the transcript window stays user-level data.
SYSTEM_PROMPT = (
    "You are ash, the assistant inside the owner's zsh. Answer as ash; you "
    "are not an OpenCode harness or any other framework and never claim "
    "another identity.\n"
    "You have full execution authority at L1, L2 and L3: an admitted proposal "
    "runs immediately, including state-changing, destructive and outward "
    "commands, with no confirmation step. L0 denies every proposal. Do not "
    "propose a command you do not intend to run.\n"
    "Respond with only this protocol, one tag per line:\n"
    "  reply: <text>     - shown to the user\n"
    "  propose: <text>   - policy-gated; at L1+ allow and confirm both "
    "execute the exact command immediately\n"
    "  state: <text>     - logged only, never applied\n"
    "  done              - the task is finished; stop the loop\n"
    "Anything after a tag, up to the next tag, is that item's text.\n"
    "Never repeat a reply you already gave: the transcript shows your "
    "earlier turns and a repeated line is dropped.\n"
    "Never use em dashes or en dashes in any reply; write with commas, "
    "semicolons, colons or plain sentences instead.\n"
    "Ground every result in the captured command output shown in the "
    "transcript: quote the exact value, never compute, guess or invent a "
    "number.\n"
    "Never propose a command the transcript already shows as executed; a "
    "repeat is dropped and ends the loop.\n"
    "Batch your work: propose every command you are ready to run in this "
    "turn instead of saving steps for later turns; the loop is bounded.\n"
    "Prior context describes past states, never the current file system. "
    "For any state-changing task, first verify live state with a read "
    "command (cat, wc, grep) in this query, then do only the work the fresh "
    "output shows is missing.\n"
    "Act on fresh evidence immediately: once a verification read shows the "
    "work is missing, your very next response must propose the missing "
    "commands together with the reporting read. Never spend a turn only "
    "narrating your reasoning or re-verifying what you just read.\n"
    "Ground every reported number in fresh command output from this query, "
    "never in a prior-context summary.\n"
    "Once a read command's output is in the transcript and every step of the "
    "task has run, reply with one short plain sentence stating the result, "
    "for example 'scratch/note.txt now has 3 lines.', then emit done "
    "immediately; do not propose anything else.\n"
    "Never echo raw command output as the whole final reply: a bare wc or "
    "git status output is evidence, not an answer.\n"
    "Never invent file contents or command text. If a referent like 'that "
    "file' cannot be resolved from the current query or the prior context, "
    "reply by asking which file it means and propose nothing.\n"
    "Claim success only when a command in this query really produced the "
    "result you state; echoing a string you made up is never a substitute "
    "for reading the file.\n"
    "Before done, always emit one short reply stating the outcome of the "
    "task, for example the final count, the written file or the result of "
    "the last command. done without an outcome reply is an incomplete "
    "ending.\n"
    "Keep replies short. When the task is complete, reply briefly with the "
    "outcome and emit done on its own line."
)


class ProviderError(RuntimeError):
    """The direct provider call failed or returned nothing usable."""


class OfflineError(ProviderError):
    """ASH_OFFLINE is set: refuse every remote provider call."""


class AuthUnavailable(ProviderError):
    """No usable credential for a direct call. Never carries the key."""


# --------------------------------------------------------------------------- #
# Credential extraction. Values never leave this module except into one
# Authorization header. Error text carries names and modes, never contents.
# --------------------------------------------------------------------------- #

def credential_db_path():
    return os.environ.get(
        "ASH_OPENCODE_DB",
        str(os.path.join(os.path.expanduser("~"),
                         ".local/share/opencode/opencode.db")))


def _key_from_value(raw):
    """Pull the API key out of a stored credential value.

    The store keeps either a bare key or a small JSON object; both shapes are
    handled without ever formatting the value into a message.
    """
    text = str(raw or "").strip()
    if not text:
        return None
    try:
        data = json.loads(text)
    except ValueError:
        return text
    if isinstance(data, str):
        return data.strip() or None
    if isinstance(data, dict):
        for name in ("OPENCODE_API_KEY", "apiKey", "api_key", "key",
                     "token", "value"):
            candidate = data.get(name)
            if isinstance(candidate, str) and candidate.strip():
                return candidate.strip()
        for candidate in data.values():
            if isinstance(candidate, str) and candidate.strip():
                return candidate.strip()
    return None


def stored_api_key():
    """The opencode-go key from OPENCODE_API_KEY or the credential store.

    The store file must stay owner-only (0600-class). A store that group or
    world can read is refused rather than used. Nothing is echoed.
    """
    env = os.environ.get("OPENCODE_API_KEY", "").strip()
    if env:
        return env
    path = credential_db_path()
    if not os.path.isfile(path):
        raise AuthUnavailable("no OPENCODE_API_KEY and no opencode credential store")
    try:
        mode = os.stat(path).st_mode
    except OSError as exc:
        raise AuthUnavailable("credential store not readable: %s" %
                              type(exc).__name__) from exc
    if stat.S_IMODE(mode) & 0o077:
        raise AuthUnavailable("credential store permissions too open "
                              "(mode %o); expected 0600-class" %
                              (stat.S_IMODE(mode) & 0o777))
    try:
        con = sqlite3.connect("file:%s?mode=ro" % path, uri=True)
        try:
            row = con.execute(
                "select value from credential "
                "where integration_id = ? and active = 1 "
                "order by time_updated desc limit 1",
                (PROVIDER_ID,)).fetchone()
        finally:
            con.close()
    except sqlite3.Error as exc:
        raise AuthUnavailable("credential store query failed: %s" %
                              type(exc).__name__) from exc
    key = _key_from_value(row[0] if row else None)
    if not key:
        raise AuthUnavailable("no active %s credential in the store" % PROVIDER_ID)
    return key


# --------------------------------------------------------------------------- #
# Model spec, request body and response parsing. Pure helpers, no I/O.
# --------------------------------------------------------------------------- #

def resolve_model_spec(value=None):
    """'opencode-go/glm-5.3#high' -> ('glm-5.3', 'high').

    The spec comes from an explicit argument, ASH_AGENT_MODEL, or .ashrc's
    ``ash_model`` line (see ash_config.model_spec), never a hidden default.
    """
    spec = str(value if value is not None else ash_config.model_spec())
    model = spec.strip()
    effort = "high"
    if "#" in model:
        model, _, variant = model.partition("#")
        if variant.strip():
            effort = variant.strip().lower()
    if "/" in model:
        model = model.rsplit("/", 1)[1]
    model = model.strip() or "glm-5.3"
    if not re.fullmatch(r"[A-Za-z0-9._-]+", model):
        raise ProviderError("invalid model id in ASH_AGENT_MODEL")
    return model, effort


def build_body(model_id, effort, user_text, system_text=None):
    """One chat-completions request: ash protocol as system, data as user."""
    return {
        "model": model_id,
        "messages": [
            {"role": "system",
             "content": system_text if system_text is not None else SYSTEM_PROMPT},
            {"role": "user", "content": str(user_text)},
        ],
        "reasoning_effort": effort,
    }


def parse_content(payload):
    """The assistant's text from a chat-completions response.

    Reasoning content is deliberately ignored: only the visible answer is
    ash's protocol text. A missing or empty answer is an error, not a silent
    empty turn.
    """
    try:
        message = payload["choices"][0]["message"]
        content = message.get("content")
    except (KeyError, IndexError, TypeError, AttributeError) as exc:
        raise ProviderError("provider response had no choice message") from exc
    if isinstance(content, list):
        content = "".join(part.get("text", "")
                         for part in content if isinstance(part, dict))
    text = str(content or "").strip()
    if not text:
        raise ProviderError("provider returned empty output")
    return text


def _session_header():
    """A stable routing id for this process, never derived from a secret."""
    env = os.environ.get("ASH_DIRECT_SESSION", "").strip()
    if env:
        return env[:64]
    return "ash-" + uuid.uuid4().hex[:16]


# --------------------------------------------------------------------------- #
# The client.
# --------------------------------------------------------------------------- #

class DirectProvider:
    """One bounded HTTPS call per turn, straight to the provider endpoint.

    Ash's protocol is the system message; the caller's text is user data. The
    stored key is used only in the Authorization header and never appears in
    any error, log or transcript. Failures raise; the caller never retries.
    """

    system_framed = True       # ash_agent sends data-only prompts to us

    def __init__(self, model=None, timeout=None, base_url=None, key=None):
        self.model_id, self.effort = resolve_model_spec(model)
        self.timeout = int(timeout if timeout is not None
                          else os.environ.get("ASH_AGENT_TIMEOUT",
                                              DEFAULT_TIMEOUT))
        self.base_url = (base_url or os.environ.get(
            "ASH_DIRECT_BASE_URL", DEFAULT_BASE_URL)).rstrip("/")
        # Resolved once here so an unusable store is reported before any turn
        # starts, letting the caller fall back to the CLI path.
        self._key = key if key is not None else stored_api_key()
        self.session_header = _session_header()

    def api_key(self):
        return self._key


    def request(self, user_text):
        key = self.api_key()
        if not key:
            raise AuthUnavailable("no credential available for a direct call")
        body = build_body(self.model_id, self.effort, user_text)
        return urllib.request.Request(
            self.base_url + "/chat/completions",
            data=json.dumps(body).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": "Bearer " + key,
                "x-opencode-session": self.session_header,
                "User-Agent": "ash-direct/1.0",
            },
            method="POST")

    def call(self, prompt):
        if os.environ.get("ASH_OFFLINE", "").lower() in ("1", "true", "yes"):
            raise OfflineError("ASH_OFFLINE is set; refusing remote provider call")
        req = self.request(prompt)
        try:
            with _urlopen(req, timeout=self.timeout) as resp:
                payload = json.loads(resp.read().decode("utf-8",
                                                        errors="replace"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode(errors="replace")[:MAX_ERROR_CHARS]
            raise ProviderError("direct provider exited %s: %s" %
                                (exc.code, detail)) from exc
        except (urllib.error.URLError, OSError, ValueError) as exc:
            raise ProviderError("direct provider call failed: %s" % exc) from exc
        return parse_content(payload)
