"""Secret redaction. Runs BEFORE anything is written to data/.

Replaces credential-shaped substrings with [REDACTED]. Conservative on purpose:
over-redaction is fine for router training (lexical shape is preserved).
"""
import re

_PATTERNS = [
    # AWS keys, GitHub tokens, generic bearer/API tokens
    (re.compile(r"AKIA[0-9A-Z]{16}"), "[REDACTED_AWS_KEY]"),
    (re.compile(r"(?i)\b(ghp|gho|github_pat)_[A-Za-z0-9_]+"), "[REDACTED_GH_TOKEN]"),
    (re.compile(r"(?i)\b(xox[baprs]-[A-Za-z0-9-]+)"), "[REDACTED_SLACK_TOKEN]"),
    (re.compile(r"(?i)\bbearer\s+[A-Za-z0-9\-._~+/=]{8,}"), "Bearer [REDACTED]"),
    # Secret name followed by ':', '=' OR a space: catches `--password hunter2`.
    # The trailing quote is intentionally consumed; over-redaction is safe here.
    (re.compile(r"(?i)\b(api[_-]?key|apikey|secret|passwd|password|token)\b[ \t]*[:=]?[ \t]*['\"]?\S+"),
     lambda m: m.group(1) + "=[REDACTED]"),
    # PEM blocks
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"),
     "[REDACTED_PRIVATE_KEY]"),
    # Long hex/base64 blobs that look like secrets (>=24 chars of token alphabet)
    (re.compile(r"\b[A-Za-z0-9_\-+/=]{24,}\b"), "[REDACTED]"),
]

#History lines wrapped by the shell's bracketed-paste/exec markers, ANSI escapes.
_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b[()][0-9A-B]|\x9b[0-9;?]*[@-~]")
_PASTE_WRAP = re.compile(r"\x1b\[200~|\x1b\[201~")


def clean_line(line: str) -> str:
    """Strip terminal escape/paste noise; keep the typed text."""
    line = _PASTE_WRAP.sub("", line)
    line = _ANSI.sub("", line)
    return line.strip()


def redact(text: str) -> str:
    out = text
    for pat, repl in _PATTERNS:
        out = pat.sub(repl, out) if isinstance(repl, str) else pat.sub(repl, out)
    return out


def clean_and_redact(line: str) -> str:
    return redact(clean_line(line))
