"""Pronunciation map for text-to-speech.

On screen you write "SPCX"; the narrator should say "Space X". The map is applied to the
narration text only (never to captions) with whole-word matching.
"""
from __future__ import annotations

import re
from typing import Dict, Mapping, Optional

DEFAULT_PRONUNCIATIONS: Dict[str, str] = {
    "SPCX": "Space X",
    "$SPCX": "Space X",
    "NROL": "N R O L",
}


def apply_pronunciations(text: str, mapping: Optional[Mapping[str, str]] = None) -> str:
    """Replace whole-word occurrences of each key with its spoken form.

    Longer keys are tried first so "$SPCX" wins over "SPCX". Keys match case-sensitively and
    only when not embedded inside a longer alphanumeric word (so "SPCXY" is left alone).
    """
    mapping = DEFAULT_PRONUNCIATIONS if mapping is None else mapping
    for key in sorted(mapping, key=len, reverse=True):
        spoken = mapping[key]
        pattern = r"(?<![A-Za-z0-9])" + re.escape(key) + r"(?![A-Za-z0-9])"
        text = re.sub(pattern, lambda _m, s=spoken: s, text)
    return text


_EMOJI = re.compile(
    "[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200D\u2B50\u2B06\u2B07\u2934\u2935]+"
)


def clean_for_speech(text: str) -> str:
    """Drop emoji and collapse whitespace so the narrator never reads symbols aloud."""
    text = _EMOJI.sub("", text)
    return re.sub(r"\s+", " ", text).strip()
