"""SoAI - URL boundaries inside running text [backend/core/formatting/prose_urls.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

__all__ = ("prose_url_end", "prose_url_pattern")


_URL_START = r"(?<![a-zA-Z0-9_])"
_URL_CHARACTER = r"""[^\s\x00-\x1f"'`<>‘’“”「」『』（）。．、，！？；：]"""
_SENTENCE_PUNCTUATION = ".,;:!?"
_BRACKET_PAIRS = (("(", ")"), ("[", "]"), ("{", "}"))


def prose_url_pattern(scheme: str) -> str:
    return rf"{_URL_START}(?:{scheme}){_URL_CHARACTER}+"


def prose_url_end(text: str, start: int, end: int) -> int:
    unmatched = {
        closing: text.count(closing, start, end) - text.count(opening, start, end)
        for opening, closing in _BRACKET_PAIRS
    }
    while end > start:
        character = text[end - 1]
        if character not in _SENTENCE_PUNCTUATION:
            if unmatched.get(character, 0) <= 0:
                break
            unmatched[character] -= 1
        end -= 1
    return end
