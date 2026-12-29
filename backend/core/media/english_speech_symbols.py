"""SoAI - English speech symbol meanings and Unicode translation [backend/core/media/english_speech_symbols.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Mapping
from functools import cache

__all__ = ("speech_symbol_readings", "speech_character_translation")


@cache
def speech_symbol_readings() -> Mapping[str, str]:
    return {
        "&": "and",
        "%": "percent",
        "+": "plus",
        "=": "equals",
        "@": "at",
        "$": "dollars",
        "£": "pounds",
        "€": "euros",
        "#": "number",
        "/": "slash",
        "°": "degrees",
        "°C": "degrees Celsius",
        "°F": "degrees Fahrenheit",
        "−": "minus",
        "-": "minus",
        "<": "less than",
        ">": "greater than",
        "×": "times",
        "÷": "divided by",
        "±": "plus or minus",
    }


@cache
def speech_character_translation() -> dict[int, int | str]:
    return str.maketrans("’‘ʼ—–…ØøŁłĐđÐðĦħŦŧıŊŋ", "''';;.OoLlDdDdHhTtiNn") | str.maketrans(
        {
            "≠": " not equal to ",
            "≮": " not less than ",
            "≯": " not greater than ",
            "≰": " not less than or equal to ",
            "≱": " not greater than or equal to ",
            "≤": " less than or equal to ",
            "≥": " greater than or equal to ",
            "Æ": "AE",
            "æ": "ae",
            "Œ": "OE",
            "œ": "oe",
            "Þ": "TH",
            "þ": "th",
            "ẞ": "SS",
            "ß": "ss",
        }
    )
