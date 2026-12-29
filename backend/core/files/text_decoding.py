"""SoAI - Strict local text preview decoding [backend/core/files/text_decoding.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import codecs
import unicodedata
from dataclasses import dataclass

from charset_normalizer import from_bytes

from core.errors.exceptions import ValidationError

__all__ = (
    "AmbiguousTextEncodingError",
    "BinaryContentError",
    "DecodedText",
    "MIME_SAMPLE_BYTES",
    "UnsupportedTextEncodingError",
    "decode_text_preview",
    "has_unicode_mark",
    "inspect_text",
)

MIME_SAMPLE_BYTES = 8192
_MARKS = (
    (codecs.BOM_UTF32_LE, "utf-32-le"),
    (codecs.BOM_UTF32_BE, "utf-32-be"),
    (codecs.BOM_UTF16_LE, "utf-16-le"),
    (codecs.BOM_UTF16_BE, "utf-16-be"),
    (codecs.BOM_UTF8, "utf-8-sig"),
)
_LEGACY_ENCODINGS = frozenset(
    (
        "cp1250",
        "cp1251",
        "cp1252",
        "cp1253",
        "cp1254",
        "cp1255",
        "cp1256",
        "cp1257",
        "cp1258",
        "shift_jis",
        "big5",
        "gb18030",
        "euc_jp",
        "euc_kr",
        "koi8_r",
        "iso8859_2",
        "iso8859_15",
    )
)


class AmbiguousTextEncodingError(ValidationError):
    code: str | int = "ambiguous_text_encoding"
    public_message: str | None = (
        "The encoding is uncertain. Try Windows-1252 or download the original file."
    )


class UnsupportedTextEncodingError(ValidationError):
    code: str | int = "unsupported_text_encoding"
    public_message: str | None = (
        "Cannot safely display this file. Download the original or convert it to UTF-8."
    )


class BinaryContentError(ValidationError):
    code: str | int = "binary_file_content"
    public_message: str | None = "This file contains binary data. Download the original file."


@dataclass(frozen=True, slots=True)
class DecodedText:
    content: str
    encoding: str
    truncated: bool


def _is_text_character(character: str) -> bool:
    if character in "\t\n\r":
        return True
    category = unicodedata.category(character)
    return category == "Cf" or category[0] in "LMNPSZ"


def _plausible(content: str) -> bool:
    if "\x00" in content:
        return False
    if content.isascii():
        return len(content.encode().translate(None, b"\t\n\r" + bytes(range(32, 127)))) * 5 <= len(
            content
        )
    return sum(1 for character in content if _is_text_character(character)) * 5 >= len(content) * 4


def _decode(raw: bytes, encoding: str, truncated: bool) -> str:
    decoder = codecs.getincrementaldecoder(encoding)()
    content = decoder.decode(raw, final=not truncated)
    if encoding != "utf-8" and content.encode(encoding) + decoder.getstate()[0] != raw:
        raise UnsupportedTextEncodingError("Non-reversible encoding.")
    if not _plausible(content):
        raise BinaryContentError("Unsafe text content.")
    return content


def _wide_encoding(sample: bytes) -> str | None:
    if b"\x00" not in sample:
        return None
    for width in (4, 2):
        units = len(sample) // width
        if units < 3:
            continue
        for offset, order in ((0, "le"), (width - 1, "be")):
            aligned = sum(
                1
                for start in range(0, units * width, width)
                if (32 <= sample[start + offset] <= 126 or sample[start + offset] in (9, 10, 13))
                and sample[start : start + width].count(0) == width - 1
            )
            if aligned >= 3 and aligned * 2 >= units:
                return f"utf-{width*8}-{order}"
    return None


def has_unicode_mark(sample: bytes) -> bool:
    return any(sample.startswith(mark) for mark, _encoding in _MARKS)


def inspect_text(sample: bytes, *, truncated: bool) -> bool:
    if not sample:
        return False
    try:
        _decode(sample, "utf-8", truncated)
    except UnicodeDecodeError:
        return (
            b"\x00" not in sample
            and sum(1 for value in sample if 32 <= value <= 126 or value in (9, 10, 13)) * 5
            >= len(sample) * 4
        )
    except BinaryContentError:
        return False
    return True


def _legacy_encoding(sample: bytes, windows_1252: bool) -> str:
    if b"\x00" in sample or sum(
        value < 32 and value not in (9, 10, 13) for value in sample
    ) * 5 > len(sample):
        raise BinaryContentError("Binary sample.")
    if not windows_1252:
        matches = from_bytes(sample)
        match = matches.best()
        if (
            len(matches) == 1
            and match
            and match.encoding in _LEGACY_ENCODINGS
            and match.coherence >= 0.5
        ):
            return match.encoding
    if not inspect_text(sample, truncated=False) or not any(
        value in b" \t\r\n=" for value in sample
    ):
        raise UnsupportedTextEncodingError("Insufficient text evidence.")
    _decode(sample, "cp1252", False)
    if not windows_1252:
        raise AmbiguousTextEncodingError("Ambiguous legacy encoding.")
    return "cp1252"


def decode_text_preview(raw: bytes, *, truncated: bool, windows_1252: bool = False) -> DecodedText:
    sample = raw[:MIME_SAMPLE_BYTES]
    try:
        for mark, encoding in _MARKS:
            if sample.startswith(mark):
                content = _decode(raw[len(mark) :], encoding.removesuffix("-sig"), truncated)
                return DecodedText(content, encoding, truncated)
        if sample and any(mark.startswith(sample) for mark, _encoding in _MARKS):
            raise UnsupportedTextEncodingError("Incomplete Unicode signature.")
        encoding = _wide_encoding(sample) or "utf-8"
        try:
            content = _decode(raw, encoding, truncated)
        except UnicodeDecodeError as exception:
            if encoding != "utf-8" or exception.start >= len(sample):
                raise
            encoding = _legacy_encoding(sample, windows_1252)
            content = _decode(raw, encoding, truncated)
        return DecodedText(content, "windows-1252" if encoding == "cp1252" else encoding, truncated)
    except UnicodeError as exception:
        raise UnsupportedTextEncodingError("Invalid text encoding.") from exception
