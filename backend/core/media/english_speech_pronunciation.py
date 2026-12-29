"""SoAI - Rule-based English pronunciation for built-in speech [backend/core/media/english_speech_pronunciation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterator, Mapping
from enum import Enum
from functools import cache

from core.media.english_speech_filenames import expand_spoken_file_references
from core.media.english_speech_lexicon import english_letter_name, english_pronunciation_lexicon
from core.media.english_speech_symbols import speech_character_translation, speech_symbol_readings
from core.media.speech_errors import build_speech_request_error

__all__ = ("SpeechPause", "english_speech_tokens", "english_word_phones")

_SMALL_NUMBERS = (
    "zero",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "eleven",
    "twelve",
    "thirteen",
    "fourteen",
    "fifteen",
    "sixteen",
    "seventeen",
    "eighteen",
    "nineteen",
)
_TENS = ("", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety")
_SPELLINGS = (
    ("eigh", "EY"),
    ("tion", "SH AH N"),
    ("sion", "ZH AH N"),
    ("cial", "SH AH L"),
    ("tial", "SH AH L"),
    ("cian", "SH AH N"),
    ("ious", "IY AH S"),
    ("igh", "AY"),
    ("dge", "JH"),
    ("tch", "CH"),
    ("ch", "CH"),
    ("sh", "SH"),
    ("th", "TH"),
    ("ph", "F"),
    ("ng", "NG"),
    ("nk", "NG K"),
    ("ck", "K"),
    ("qu", "K W"),
    ("wh", "W"),
    ("ee", "IY"),
    ("ea", "IY"),
    ("ai", "EY"),
    ("ay", "EY"),
    ("oa", "OW"),
    ("oi", "OY"),
    ("oy", "OY"),
    ("ow", "AW"),
    ("ou", "AW"),
    ("oo", "UW"),
    ("au", "AO"),
    ("aw", "AO"),
    ("er", "ER"),
    ("ir", "ER"),
    ("ur", "ER"),
    ("ar", "AA R"),
    ("or", "AO R"),
)


@cache
def _letter_phones() -> Mapping[str, str]:
    return {
        "a": "AE",
        "b": "B",
        "c": "K",
        "d": "D",
        "e": "EH",
        "f": "F",
        "g": "G",
        "h": "HH",
        "i": "IH",
        "j": "JH",
        "k": "K",
        "l": "L",
        "m": "M",
        "n": "N",
        "o": "AA",
        "p": "P",
        "q": "K",
        "r": "R",
        "s": "S",
        "t": "T",
        "u": "AH",
        "v": "V",
        "w": "W",
        "x": "K S",
        "y": "Y",
        "z": "Z",
    }


@cache
def _long_vowels() -> Mapping[str, str]:
    return {"a": "EY", "e": "IY", "i": "AY", "o": "OW", "u": "UW"}


_TOKEN = (
    r"[A-Za-z]+(?:'[A-Za-z]+)*|"
    r"(?P<amount>(?:[$£€][+−-]?|(?<![\w.,])[+−-][$£€]?)?"
    r"(?:[0-9]+(?:,[0-9]{3})*(?:\.[0-9]+)?|(?<![\w.])\.[0-9]+))|"
    r"°[CF](?![A-Za-z])|\n+|[^\s]"
)
_CURRENCY_SYMBOLS = ("$", "£", "€")
_VOICELESS_FINALS = frozenset(("F", "K", "P", "S", "SH", "T", "TH", "CH"))
_SIBILANT_FINALS = frozenset(("S", "Z", "SH", "ZH", "CH", "JH"))


class SpeechPause(Enum):
    COMMA = "BREAK"
    SENTENCE = "PAUSE"
    QUESTION = "QUESTION"


@cache
def _punctuation_pauses() -> Mapping[str, SpeechPause]:
    return {
        ".": SpeechPause.SENTENCE,
        "?": SpeechPause.QUESTION,
        "!": SpeechPause.SENTENCE,
        ":": SpeechPause.COMMA,
        ";": SpeechPause.COMMA,
        ",": SpeechPause.COMMA,
    }


def _number_words(number: int) -> Iterator[str]:
    if number >= 1000:
        yield from _number_words(number // 1000)
        yield "thousand"
        number %= 1000
        if not number:
            return
    if number >= 100:
        yield _SMALL_NUMBERS[number // 100]
        yield "hundred"
        number %= 100
        if not number:
            return
    if number < 20:
        yield _SMALL_NUMBERS[number]
    else:
        yield _TENS[number // 10]
        if number % 10:
            yield _SMALL_NUMBERS[number % 10]


def _known_inflection(word: str) -> tuple[str, ...]:
    for ending in ("'s", "ing", "ed", "s", "es"):
        if not word.endswith(ending):
            continue
        stem = word[: -len(ending)]
        if len(stem) < 2:
            continue
        candidates = [stem]
        if ending in ("ing", "ed"):
            candidates.append(f"{stem}e")
            if stem[-1] == stem[-2] and stem[-1] not in "aeiou":
                candidates.append(stem[:-1])
        if stem.endswith("i") and ending in ("ed", "es"):
            candidates.append(f"{stem[:-1]}y")
        for candidate in candidates:
            pronunciation = english_pronunciation_lexicon().get(candidate)
            if pronunciation is None:
                continue
            phones = pronunciation
            final = phones[-1].rstrip("012")
            if ending == "ing":
                return (*phones, "IH0", "NG")
            if ending == "ed":
                suffix = (
                    ("IH0", "D")
                    if final in ("D", "T")
                    else (("T",) if final in _VOICELESS_FINALS else ("D",))
                )
            else:
                suffix = (
                    ("IH0", "Z")
                    if final in _SIBILANT_FINALS
                    else (("S",) if final in _VOICELESS_FINALS else ("Z",))
                )
            return (*phones, *suffix)
    return ()


def _spoken_words(word: str) -> tuple[str, ...]:
    if len(word) <= 1 or not word.isupper():
        return (word,)
    lexicon = english_pronunciation_lexicon()
    letter_names = tuple(
        name for letter in word.replace("'", "") for name in english_letter_name(letter).split()
    )
    known = lexicon.get(word.lower())
    if known is None or word in ("AI", "US"):
        return letter_names
    letter_phones = tuple(phone.rstrip("012") for name in letter_names for phone in lexicon[name])
    return (
        letter_names if letter_phones == tuple(phone.rstrip("012") for phone in known) else (word,)
    )


def english_word_phones(word: str) -> Iterator[str]:
    normalized = word.lower()
    if known := english_pronunciation_lexicon().get(normalized):
        yield from known
        return
    if inflected := _known_inflection(normalized):
        yield from inflected
        return
    normalized = normalized.replace("'", "")
    index = 2 if normalized.startswith(("kn", "wr", "gn")) else 0
    if index:
        yield _letter_phones()[normalized[1]]
    while index < len(normalized):
        letter = normalized[index]
        tail = normalized[index + 1 : index + 3]
        at_end = index + 1 == len(normalized)
        if spelling := next(
            (entry for entry in _SPELLINGS if normalized.startswith(entry[0], index)), None
        ):
            letters, phones = spelling
            yield from phones.split()
            index += len(letters)
            continue
        if (
            letter in _long_vowels()
            and index + 3 == len(normalized)
            and tail[0] not in _long_vowels()
            and tail[1] == "e"
        ):
            yield _long_vowels()[letter]
            tail = tail[:-1]
            if tail[0] in "cg":
                yield "S" if tail[0] == "c" else "JH"
                return
            normalized = normalized[:-1]
        elif letter == "e" and at_end and len(normalized) > 2:
            if normalized.endswith("le") and normalized[-3] not in _long_vowels():
                yield "AH"
        elif letter in "cg" and tail.startswith(("e", "i", "y")):
            yield "S" if letter == "c" else "JH"
        elif letter == "y" and index:
            yield "IY" if at_end else "IH"
        elif letter == "s" and at_end and index and normalized[index - 1] in "bdglmnrvwy":
            yield "Z"
        else:
            yield from _letter_phones()[letter].split()
        index += 2 if tail.startswith(letter) else 1


def _amount_words(amount: str) -> Iterator[str]:
    currency = amount[0] if amount[0] in _CURRENCY_SYMBOLS else ""
    if currency:
        amount = amount[1:]
    if amount[0] in "+-−":
        yield "plus" if amount[0] == "+" else "minus"
        amount = amount[1:]
    if amount[0] in _CURRENCY_SYMBOLS:
        currency = amount[0]
        amount = amount[1:]
    integer, separator, fraction = amount.replace(",", "").partition(".")
    if len(integer) > 6 or (len(integer) > 1 and integer[0] == "0"):
        yield from (_SMALL_NUMBERS[int(digit)] for digit in integer)
    elif integer:
        yield from _number_words(int(integer))
    if separator:
        yield "point"
        yield from (_SMALL_NUMBERS[int(digit)] for digit in fraction)
    if currency:
        name = speech_symbol_readings()[currency]
        yield name[:-1] if integer == "1" and not fraction.strip("0") else name


def english_speech_tokens(text: str) -> Iterator[str | SpeechPause]:
    normalized = unicodedata.normalize(
        "NFKD", unicodedata.normalize("NFC", text).translate(speech_character_translation())
    )
    normalized = "".join(
        character for character in normalized if not unicodedata.combining(character)
    )
    normalized = expand_spoken_file_references(normalized)
    normalized = re.sub(
        r"(?<![\w])(?:[0-9]{3}-){1,2}[0-9]{4}(?![\w])",
        lambda match: match.group().replace("-", " "),
        normalized,
    )
    for match in re.finditer(_TOKEN, normalized):
        token = match.group()
        if token[0].isascii() and token[0].isalpha():
            yield from _spoken_words(token)
        elif match.group("amount"):
            yield from _amount_words(token)
        elif pause := _punctuation_pauses().get(token):
            yield pause
        elif token.startswith("\n"):
            yield SpeechPause.SENTENCE if len(token) > 1 else SpeechPause.COMMA
        elif reading := speech_symbol_readings().get(token):
            previous = normalized[match.start() - 1 : match.start()]
            following = normalized[match.end() : match.end() + 1]
            if token == "-" and previous.isalpha() and following.isalpha():
                continue
            yield from reading.split()
        elif token.isalpha() or token.isnumeric():
            raise build_speech_request_error(
                "Built-in speech requires English text in the Latin alphabet.", param="input"
            )
