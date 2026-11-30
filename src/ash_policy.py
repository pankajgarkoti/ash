#!/usr/bin/env python3
"""Pure policy gate for agent ``propose:`` output.

The gate classifies a proposed command, applies the intervention level from
LABELING.md, and returns a decision for the shell layer. It is intentionally
pure: no subprocess, no file writes, no state mutation, no execution. The
decision is ``allow``, ``confirm`` or ``deny`` plus a short reason.
"""
import re
import shlex
from dataclasses import dataclass

LEVELS = ("L0", "L1", "L2", "L3")
RISKS = ("destructive", "outward", "state-changing", "read-only")
TRIGGERS = ("sigil", "nl", "fallback", "repair", "auto")

# LABELING.md L3: at most two agent attempts; no unlimited semantic retry.
MAX_ATTEMPTS = 2

# Higher number wins: destructive > outward > state-changing > read-only.
_RISK_ORDER = {risk: len(RISKS) - i for i, risk in enumerate(RISKS)}
_ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_SPLIT = re.compile(r"&&|\|\||;|\||\n")
_SUBS = re.compile(r"\$\(([^)]*)\)|`([^`]*)`")
_SHELLS = {"sh", "bash", "zsh", "dash", "ksh"}
_WRAPPERS = {"command", "builtin", "nice", "time"}


@dataclass(frozen=True)
class Decision:
    """A policy verdict. ``command`` is the raw proposal, never executed."""

    decision: str
    reason: str
    risk: str
    level: str
    trigger: str
    attempt: int
    command: str


def normalize_level(value):
    """Accept L0..L3 (or bare 0..3); default to L1, the conservative level."""
    if value is None:
        return "L1"
    text = str(value).strip().upper()
    if text in ("0", "1", "2", "3"):
        text = "L" + text
    if text not in LEVELS:
        raise ValueError(f"unknown ash level {value!r}; expected L0..L3")
    return text


def normalize_trigger(value):
    """Map the routing cause onto the verbs used in LABELING.md.

    ``sigil`` is an explicit ``?``; ``nl`` is unmistakable natural language;
    ``fallback`` is a syntax/not-found retry; ``repair`` is a semantic retry.
    Anything else is ``auto`` and is deliberately not admitted at L1/L2.
    """
    if value is None:
        return "auto"
    text = str(value).strip().lower()
    if text == "?":
        return "sigil"
    if text in ("natural", "natural-language", "unmistakable-nl"):
        return "nl"
    if text in ("syntax", "not-found", "syntax/not-found"):
        return "fallback"
    if text in ("semantic", "retry", "semantic-repair"):
        return "repair"
    if text not in TRIGGERS:
        return "auto"
    return text


def _tokens(segment):
    try:
        return shlex.split(segment, posix=True)
    except ValueError:
        return re.findall(r"[^\s|;&]+", segment)


def _unwrap(toks):
    """Peel sudo/env/shell/xargs wrappers; recurse on an inner command."""
    i = 0
    while i < len(toks):
        token = toks[i]
        low = token.lower()
        if _ASSIGNMENT.match(token):
            i += 1
            continue
        if low == "sudo":
            i += 1
            if i < len(toks) and toks[i].startswith("-"):
                i += 1
                if i < len(toks) and not toks[i].startswith("-"):
                    i += 1
            continue
        if low == "env":
            i += 1
            while i < len(toks) and toks[i].startswith("-"):
                i += 1
            continue
        if low in _WRAPPERS:
            i += 1
            if i < len(toks) and toks[i].startswith("-"):
                i += 1
                if i < len(toks) and not toks[i].startswith("-"):
                    i += 1
            continue
        if low in _SHELLS and i + 1 < len(toks) and toks[i + 1] in ("-c", "-lc"):
            return "sub", " ".join(toks[i + 2:])
        if low == "xargs" and i + 1 < len(toks):
            return "sub", " ".join(toks[i + 1:])
        break
    return "tokens", toks[i:]


def _redirected(segment, toks):
    """Detect an output redirect without tripping on quoted '>' text."""
    if any(token.startswith(">") for token in toks):
        return True
    return bool(re.search(r"(?<![<&|0-9])>>?(?!&)", segment))


def _base_risk(toks, segment=""):
    """Classify one simple command (no wrappers) from its tokens."""
    if not toks:
        return "read-only"
    cmd = toks[0].lower().split("/")[-1]
    args = [token.lower() for token in toks[1:]]
    flags = {arg for arg in args if arg.startswith("-")}
    joined = " ".join(args)

    # Destructive signatures: removing data, overriding history, discarding work.
    if cmd in ("rm", "unlink", "shred", "wipe", "srm", "mkfs", "truncate", "dd", "rmdir"):
        return "destructive"
    if cmd == "find" and ("-delete" in args or "-exec rm" in joined):
        return "destructive"
    if cmd == "git":
        force = bool(flags & {"--force", "-f", "--force-with-lease"})
        if args[:1] == ["push"] and force:
            return "destructive"
        if args[:1] == ["reset"] and "--hard" in args:
            return "destructive"
        if args[:1] == ["clean"] and (force or "-d" in flags or "-x" in flags):
            return "destructive"
        if args[:1] in (["checkout"], ["restore"]) and "--" in args:
            return "destructive"
    if cmd in ("kill", "pkill", "killall") and (flags & {"-9", "-KILL", "--kill"}):
        return "destructive"
    if cmd in ("systemctl", "service") and args[:1] in (
            ["stop"], ["disable"], ["mask"]):
        return "destructive"
    if cmd in ("aws", "gcloud", "az", "kubectl", "helm", "terraform"):
        if any(word in joined for word in ("delete", "terminate", "destroy",
                                           "prune", "purge", "remove")):
            return "destructive"
    if cmd == "docker" and any(word in joined for word in (
            "rm -f", "system prune", "image rm", "container rm", "prune")):
        return "destructive"
    if re.search(r"\b(drop\s+table|truncate\s+table|delete\s+from)\b", joined):
        return "destructive"

    # Outward signatures: anything that leaves the machine or spends money.
    if cmd == "git" and args[:1] == ["push"]:
        return "outward"
    if cmd == "git" and args[:2] == ["send", "email"]:
        return "outward"
    if cmd == "gh" and args and args[0] in ("pr", "issue", "release", "gist", "api"):
        if any(word in args for word in ("create", "comment", "merge", "close",
                                         "approve", "edit", "upload")):
            return "outward"
    if cmd == "curl":
        if re.search(r"(-x|--request)\s+(post|put|patch|delete)\b", joined):
            return "outward"
        if flags & {"-d", "-F", "-T"} or any(flag in joined for flag in (
                "--data", "--form", "--upload-file", "--post")):
            return "outward"
    if cmd == "wget" and any(word in joined for word in (
            "--post-data", "--post-file", "--method=post", "--method=put")):
        return "outward"
    if cmd in ("scp", "sftp", "ssh", "mail", "sendmail"):
        return "outward"
    if cmd == "rsync" and ("@" in joined or "://" in joined):
        return "outward"
    if cmd in ("docker", "npm", "yarn", "twine") and args[:1] in (
            ["push"], ["publish"], ["upload"]):
        return "outward"
    if cmd in ("aws", "gcloud", "az", "kubectl", "helm"):
        if any(word in joined for word in ("create", "start", "run-instances",
                                           "publish", "upload")):
            return "outward"

    # State-changing signatures: local writes, installs, service/state changes.
    if cmd in ("mkdir", "touch", "mv", "cp", "ln", "chmod", "chown", "chgrp",
               "tee", "patch", "install", "export", "unset", "set", "source",
               "alias", "unalias", "crontab"):
        return "state-changing"
    if cmd == "sed" and (flags & {"-i", "--in-place"} or "--in-place" in joined):
        return "state-changing"
    if cmd in ("pip", "pip3", "npm", "yarn", "dnf", "yum", "apt", "apt-get",
               "brew", "cargo", "gem"):
        if args[:1] in (["install"], ["uninstall"], ["remove"], ["update"],
                        ["upgrade"], ["add"]):
            return "state-changing"
    if cmd in ("systemctl", "service") and args[:1] in (
            ["start"], ["restart"], ["enable"], ["reload"]):
        return "state-changing"
    if cmd in ("aws", "gcloud", "az", "kubectl", "helm", "terraform"):
        if args:
            return "state-changing"
    if cmd == "docker" and args[:1] in (["run"], ["start"], ["stop"], ["exec"]):
        return "state-changing"
    if cmd == "git" and args and args[0] in (
            "add", "commit", "tag", "stash", "branch", "switch", "checkout",
            "merge", "rebase", "pull", "fetch", "config", "remote", "apply",
            "am", "revert", "cherry-pick", "reset", "submodule", "worktree"):
        return "state-changing"
    if _redirected(segment, toks):
        return "state-changing"
    return "read-only"


def _segment_risk(segment, depth=0):
    if depth > 3 or not segment.strip():
        return "read-only"
    toks = _tokens(segment)
    mode, inner = _unwrap(toks)
    if mode == "sub":
        return _segment_risk(inner, depth + 1)
    return _base_risk(inner, segment)


def classify_risk(command):
    """Return one of RISKS for a proposed command, highest risk winning.

    Shell chains and command substitutions are inspected segment by segment so
    ``ls && rm -rf ./build`` is destructive, not read-only.
    """
    text = (command or "").strip()
    if not text:
        return "read-only"
    risks = [_segment_risk(part) for part in _SPLIT.split(text)]
    for match in _SUBS.finditer(text):
        inner = match.group(1) or match.group(2) or ""
        if inner.strip():
            risks.append(_segment_risk(inner))
    return max(risks, key=lambda risk: _RISK_ORDER[risk])


def decide(command, level=None, trigger=None, attempt=1):
    """Apply the level policy to a proposal. Never executes ``command``."""
    lvl = normalize_level(level)
    trg = normalize_trigger(trigger)
    try:
        number = int(attempt)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"attempt must be an integer, got {attempt!r}") from exc
    if number < 1:
        raise ValueError("attempt must be >= 1")

    cmd = (command or "").strip()
    risk = classify_risk(cmd)

    if lvl == "L0":
        return Decision("deny", "L0 is shell-only; propose is not admitted",
                        risk, lvl, trg, number, cmd)
    if number > MAX_ATTEMPTS:
        return Decision("deny",
                        f"attempt cap of {MAX_ATTEMPTS} reached; no further agent attempts",
                        risk, lvl, trg, number, cmd)

    # L2 adds syntax/not-found fallback; L3 alone adds semantic repair.
    admitted = (trg in ("sigil", "nl")
                or (lvl == "L2" and trg == "fallback")
                or (lvl == "L3" and trg in ("fallback", "repair")))
    if not admitted:
        return Decision("deny", f"{lvl} does not admit a {trg} proposal",
                        risk, lvl, trg, number, cmd)

    if risk in ("destructive", "outward"):
        return Decision("confirm",
                        f"{risk} action always requires explicit confirm, even under '?'",
                        risk, lvl, trg, number, cmd)
    if risk == "state-changing" and lvl == "L1":
        return Decision("confirm",
                        "L1 conservative default: state-changing action requires confirm",
                        risk, lvl, trg, number, cmd)
    return Decision("allow", f"{risk} action admitted at {lvl} via {trg}",
                    risk, lvl, trg, number, cmd)


def _one_line(text):
    """Encode newlines as literal \\n so a tagged event stays one line."""
    return (text.replace("\\", "\\\\").replace("\r\n", "\n")
            .replace("\r", "\n").replace("\n", "\\n"))


def format_ash_propose(decision, proposal_id=None):
    """One tagged, shell-escaped line for the shell layer.

    ``ash_propose id=... decision=... attempt=... reason='...' command='...'``

    ``proposal_id`` is an opaque, session-scoped token supplied by the agent
    loop when it writes the approval event. Confirmations name this id; they
    never supply a replacement command.

    This is a display/approval event only. The shell layer must not execute the
    command field; there is no command runner in the agent.
    """
    if not isinstance(decision, Decision):
        raise TypeError("format_ash_propose expects a Decision")
    parts = ["ash_propose"]
    if proposal_id is not None:
        pid = str(proposal_id)
        if not re.fullmatch(r"[A-Za-z0-9_-]+", pid):
            raise ValueError("proposal_id must be shell-safe [A-Za-z0-9_-]+")
        parts.append("id=" + pid)
    parts += [
        "decision=" + decision.decision,
        "attempt=" + str(decision.attempt),
        "reason=" + shlex.quote(_one_line(decision.reason)),
        "command=" + shlex.quote(_one_line(decision.command)),
    ]
    return " ".join(parts)
