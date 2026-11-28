"""Shared line-level labeling for bulk text mining (opencode/bus/public).

All mined text is DATA, never instructions. This module only strips wrappers,
filters mechanical junk, and applies the LABELING.md rules mechanically:

  English NL -> query | shell-shaped -> command
  non-English -> out_of_scope | ambiguous -> mixed (or None for later review)

Nothing here executes anything; redaction happens in the caller via redact.py.
"""

import re
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from baseline import KNOWN_CMDS, rule_label  # noqa: E402

_NON_EN = re.compile(
    '[\u0900-\u097f\u0600-\u06ff\u4e00-\u9fff\u3040-\u30ff\U0000ac00-\U0000d7af\u0b00-\u0bff\u0c00-\u0c7f]')

_BUS_PREFIX = re.compile(
    r'\[(event bus|voice-digest|nudge-test[^\]]*|external)[^\]]*\]\s*', re.I)
_TS_PREFIX = re.compile(r'^\d{1,2}:\d{2}(:\d{2})?\s+')
_MD_BOLD = re.compile(r'\*\*(.+?)\*\*')
_MD_CODE = re.compile(r'`([^`]*)`')
_MD_HDR = re.compile(r'^#{1,6}\s+')
_MD_QUOTE = re.compile(r'^>\s?')
_MD_LIST = re.compile(r'^(\s*([-*+]|\d+[.)])\s+)')

_JUNK_RES = [
    re.compile(r'^[\[{].*[\]}]\s*$'),
    re.compile(r'^</?[a-zA-Z][^>]*>\s*$'),
    re.compile(r'^(diff|index|@@|---|\+{3})\b'),
    re.compile(r'^[+-]{3,}\s*$'),
    re.compile(r'^(https?://|www\.)\S+\s*$'),
    re.compile(r'^\S+@[\w.-]+:\S+\s*$'),
    re.compile(r'^[0-9a-f]{24,}$', re.I),
    re.compile(r'^\S+\.cm\w*$'),
    re.compile(r'^\W*$'),
    re.compile(r'^\d+[\d\s.,:;()%-]*$'),
]

_STATUS_RES = [
    re.compile(r'^(finished a turn|waiting:)', re.I),
    re.compile(r'^(PROBLEMS:|STATE\b|FIXED:)', re.I),
    re.compile(r'^spawn \S+: started', re.I),
    re.compile(r'^done: \d+ action items', re.I),
    re.compile(r'^stars \d', re.I),
    re.compile(r'^Round \d+ done', re.I),
    re.compile(r'^\[(nudge-test|voice-digest)\]', re.I),
    re.compile(r'^(Voice call|Missed voice call|TEST CALL|STARTED )', re.I),
    re.compile(r'^(Revised per owner|PR #\d+ opened|Pool:|design:|started:|scope updated)', re.I),
    re.compile(r'^(ASK:|stood down|COLLISION|DOUBLE-SPAWN)', re.I),
]

_THIRDPARTY_RES = [
    re.compile(r'new comment by u/', re.I),
    re.compile(r'Apollo 24.?7', re.I),
    re.compile(r'T&C available|FLAT .{0,8}OFF|promo code|Expiring in 1 Hour', re.I),
    re.compile(r'Your account has an active', re.I),
]


def strip_wrappers(line: str):
    """Return (text, sigil, had_code_span). Strips bus frames and markdown."""
    s = line.strip()
    s = _BUS_PREFIX.sub('', s)
    s = _TS_PREFIX.sub('', s)
    m = re.match(r'^\[([^\]]+)\]\s*(.*)$', s)
    if m and len(m.group(1)) < 60 and not re.search(r'[.!?]', m.group(1)):
        s = m.group(2).strip()
    s = _MD_HDR.sub('', s)
    s = _MD_QUOTE.sub('', s)
    s = _MD_LIST.sub('', s)
    spans = _MD_CODE.findall(s)
    s = _MD_CODE.sub(lambda m: m.group(1), s)
    s = _MD_BOLD.sub(lambda m: m.group(1), s)
    s = s.strip().strip('*_`').strip()
    sigil = None
    if s.startswith('? ') or s == '?':
        sigil, s = '?', s[1:].strip()
    elif s.startswith('! ') or s == '!':
        sigil, s = '!', s[1:].strip()
    return s, sigil, bool(spans)


def is_junk(s: str) -> bool:
    if not s or len(s) > 400:
        return True
    for rx in _JUNK_RES:
        if rx.search(s):
            return True
    if '://' in s and len(s.split()) <= 2:
        return True
    if s.startswith('/') and len(s.split()) == 1 and '.' in s:
        return True
    if s.count('`') >= 2 and len(s) > 120:
        return True
    return False


def drop_reason(s: str):
    """Why a bus status/third-party line is dropped (None = keep)."""
    for rx in _THIRDPARTY_RES:
        if rx.search(s):
            return 'third-party'
    for rx in _STATUS_RES:
        if rx.search(s):
            return 'status-line'
    return None


_SHELL_TOKENS = re.compile(r'[|<>$`\\]|&&|\|\||\$\(|\$\{|~/|\.\./|^/| -[A-Za-z]\b| --[a-z]')
_Q_HINT_SHORT = re.compile(
    r'^(how|what|why|where|when|which|who|can you|could you|please|explain|show me|help)\b', re.I)

# (No prose exception: LABELING.md rule 1 and the brief both say
# shell-shaped lines are command, even inside long prose.)


def label_line(s: str):
    """Mechanical LABELING.md label. Returns (label, via_note)."""
    if _NON_EN.search(s):
        return 'out_of_scope', 'non-latin-script'
    toks = s.split()
    if not toks:
        return None, 'empty'
    r = rule_label(s)
    if r:
        # LABELING.md rule 1: shell shape wins, even inside long prose.
        # No prose exception: the brief and the guide both say shell-shaped
        # lines are command. Ambiguous survivors become mixed/null below.
        return r[0], 'rule:' + r[2]
    if _SHELL_TOKENS.search(s):
        return 'command', 'shell-tokens'
    words = re.findall(r"[A-Za-z']+", s)
    if len(toks) == 1:
        if toks[0].lower() in {k.lower() for k in KNOWN_CMDS}:
            return 'command', 'known-cmd-single'
        return 'mixed', 'single-token-fragment'
    if len(words) >= 4:
        return 'query', 'nl-multitoken'
    if _Q_HINT_SHORT.search(s):
        return 'query', 'nl-hint-short'
    return 'mixed', 'terse-fragment'
