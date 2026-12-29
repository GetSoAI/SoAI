"""SoAI - Bundled speech pronunciation dictionary [backend/core/media/english_speech_lexicon.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import zlib
from collections.abc import Mapping
from functools import cache
from gzip import GzipFile
from importlib.resources import files
from io import TextIOWrapper
from types import MappingProxyType

from core.errors.exceptions import StateError

__all__ = ("ENGLISH_PHONEMES", "english_letter_name", "english_pronunciation_lexicon")

ENGLISH_LETTER_NAMES = (
    "ay",
    "bee",
    "see",
    "dee",
    "ee",
    "ef",
    "gee",
    "aitch",
    "eye",
    "jay",
    "kay",
    "ell",
    "em",
    "en",
    "oh",
    "pee",
    "cue",
    "r",
    "ess",
    "tea",
    "you",
    "vee",
    "double you",
    "ex",
    "why",
    "zee",
)

ENGLISH_PHONEMES = frozenset(
    (
        "AA",
        "AE",
        "AH",
        "AO",
        "AW",
        "AY",
        "B",
        "CH",
        "D",
        "DH",
        "EH",
        "ER",
        "EY",
        "F",
        "G",
        "HH",
        "IH",
        "IY",
        "JH",
        "K",
        "L",
        "M",
        "N",
        "NG",
        "OW",
        "OY",
        "P",
        "R",
        "S",
        "SH",
        "T",
        "TH",
        "UH",
        "UW",
        "V",
        "W",
        "Y",
        "Z",
        "ZH",
    )
)


def english_letter_name(letter: str) -> str:
    return ENGLISH_LETTER_NAMES[ord(letter.upper()) - ord("A")]


@cache
def english_pronunciation_lexicon() -> Mapping[str, tuple[str, ...]]:
    source = files("core.media").joinpath("speech_assets", "cmudict", "cmudict.dict.gz")
    lexicon: dict[str, tuple[str, ...]] = {}
    try:
        with (
            source.open("rb") as bundle,
            GzipFile(fileobj=bundle) as decoded,
            TextIOWrapper(decoded, encoding="utf-8", errors="strict") as dictionary,
        ):
            for line in dictionary:
                word, _, declaration = line.partition(" ")
                if "(" not in word:
                    phones = tuple(declaration.partition("#")[0].split())
                    if phones:
                        lexicon[word] = phones
    except (EOFError, OSError, UnicodeError, zlib.error) as error:
        raise StateError("The built-in speech pronunciation dictionary is unavailable.") from error
    if not lexicon:
        raise StateError("The built-in speech pronunciation dictionary is empty.")
    lexicon.update(
        {
            "aitch": ("EY1", "CH"),
            "ef": ("EH1", "F"),
            "metadata": ("M", "EH1", "T", "AH0", "D", "EY2", "T", "AH0"),
            "soai": ("S", "OW1", "EY2", "AY2"),
            "read": ("R", "IY1", "D"),
        }
    )
    return MappingProxyType(lexicon)
