"""SoAI - Audible file extensions in English speech [backend/core/media/english_speech_filenames.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import re

from core.files.extensions.catalog import known_file_extensions
from core.media.english_speech_lexicon import english_letter_name

__all__ = ("expand_spoken_file_references",)

_REFERENCE_URL = r"(?:[A-Za-z][A-Za-z0-9+.-]*://|(?i:www\.))[^\s<>\"`]+"
_REFERENCE_FILENAME = r"(?P<filename>[\w.-]*\.[A-Za-z0-9][A-Za-z0-9_+-]*)(?![\w@+-]|\.[\w.])"
_HOSTNAME_SUFFIXES = frozenset(("ai", "app", "com", "dev", "info", "io", "net", "org"))
_STEM_SEPARATOR = r"[_-]+|(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])"
_README = r"\breadme\b"
_DOTTED_INITIALS = r"[A-Za-z](?:\.[A-Za-z])+\."
_VERSION_NUMBER = r"[vV]?[0-9]+(?:\.[0-9]+)+"


def _spoken_file_reference(match: re.Match[str]) -> str:
    filename = match.group("filename")
    if filename is None:
        return match.group()
    stem, _, suffix = filename.rpartition(".")
    extension = suffix.lower()
    known_extensions = known_file_extensions()
    if extension not in known_extensions or re.fullmatch(_VERSION_NUMBER, filename):
        return filename
    previous_character = match.string[match.start() - 1 : match.start()]
    has_path_separator = previous_character in ("/", "\\")
    next_character = match.string[match.end() : match.end() + 1]
    if not has_path_separator and re.fullmatch(_DOTTED_INITIALS, f"{filename}{next_character}"):
        return filename
    if (
        extension in _HOSTNAME_SUFFIXES
        and stem
        and not has_path_separator
        and "_" not in stem
        and not suffix.isupper()
    ):
        return filename
    stem_parts = stem.split(".")
    suffixes = [suffix]
    while len(stem_parts) > 1 and stem_parts[-1].lower() in known_extensions:
        suffixes.append(stem_parts.pop())
    stem_words = re.sub(_STEM_SEPARATOR, " ", " dot ".join(stem_parts)).strip()
    stem_words = re.sub(_README, "read me", stem_words, flags=re.IGNORECASE)
    suffix_words = " dot ".join(
        " ".join(
            english_letter_name(character) if character.isalpha() else character
            for character in part
        )
        for part in reversed(suffixes)
    )
    return f"{stem_words} dot {suffix_words}".strip()


def expand_spoken_file_references(text: str) -> str:
    pattern = rf"(?<![\w.@+-])(?:{_REFERENCE_URL}|{_REFERENCE_FILENAME})"
    return re.sub(pattern, _spoken_file_reference, text)
