"""Character-level text rules shared by every stage (Markdown rule 11)."""

from __future__ import annotations

import unicodedata

LIGATURES = {
    "ﬀ": "ff",
    "ﬁ": "fi",
    "ﬂ": "fl",
    "ﬃ": "ffi",
    "ﬄ": "ffl",
    "ﬅ": "ſt",
    "ﬆ": "st",
}
SOFT_HYPHEN = "­"
NBSP = " "
LINE_BREAKERS = {"\u0085", " ", " "}


def is_control(ch: str) -> bool:
    """True for characters Markdown rule 1 forbids (other than tab inside code)."""
    return ch in LINE_BREAKERS or unicodedata.category(ch) == "Cc"


def normalize_char(ch: str) -> str:
    """Apply rule 11 to one character; control characters become a space."""
    if ch in LIGATURES:
        return LIGATURES[ch]
    if ch == SOFT_HYPHEN:
        return ""
    if ch == NBSP:
        return " "
    if is_control(ch):
        return " "
    return ch


def conserved(text: str) -> str:
    """The characters of ``text`` that the conservation rule (6.1) compares."""
    return "".join(ch for ch in text if not ch.isspace() and not is_control(ch))


def clean_metadata(value: str | None) -> str | None:
    """Metadata text on one line, with rule 1 and 11 applied; ``None`` if empty."""
    if value is None:
        return None
    out = "".join(normalize_char(ch) if ch != "﻿" else "" for ch in value)
    out = " ".join(out.split())
    return out or None
