"""Small text helpers shared by the parser and destination matcher."""

from __future__ import annotations

import difflib
import re

FUZZY_CUTOFF = 0.8
BACKLOAD_RE = re.compile(r"\bback[\s-]?load\b", re.I)
WAIT_RE = re.compile(
    r"\bwait(?:ing|ed)?\b\D*?(\d+(?:\.\d+)?)\s*(?:hours?|hrs?|h)\b", re.I
)


def normalise(text: str) -> str:
    """Lowercase, drop punctuation, collapse spaces - used for route matching."""
    text = str(text or "").lower().strip()
    text = re.sub(r"[^a-z0-9\s]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def is_backload_line(line: str) -> bool:
    """Recognise 'back load', 'backload', typos and 'Back Load crown to ...'."""
    text = normalise(line)
    if not text:
        return False
    if BACKLOAD_RE.search(text):
        return True
    # Fuzzy fallback: whole line, first two words, and individual leading words
    # (so typos like "Backlod" still match "backload").
    for candidate in ("back load", "backload"):
        if difflib.SequenceMatcher(None, text, candidate).ratio() >= FUZZY_CUTOFF:
            return True
        first_two = " ".join(text.split()[:2])
        if difflib.SequenceMatcher(None, first_two, candidate).ratio() >= FUZZY_CUTOFF:
            return True
        for word in text.split()[:4]:
            if difflib.SequenceMatcher(None, word, candidate).ratio() >= FUZZY_CUTOFF:
                return True
    return False
