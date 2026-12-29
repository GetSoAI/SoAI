"""SoAI - Incremental terminal UTF-8 decoding [backend/core/terminal/output_text.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from codecs import IncrementalDecoder, getincrementaldecoder
from re import sub

__all__ = (
    "create_output_decoder",
    "decode_output_prefix",
    "is_output_byte_boundary",
    "normalize_output_text",
)


def create_output_decoder() -> IncrementalDecoder:
    return getincrementaldecoder("utf-8")(errors="surrogateescape")


def normalize_output_text(text: str) -> str:
    if text.isascii():
        return text
    return sub(r"[\udc80-\udcff]", "\ufffd", text)


def decode_output_prefix(data: bytes, *, max_chars: int, final: bool) -> tuple[str, int]:
    decoder = create_output_decoder()
    decoded = decoder.decode(data, final=final)[:max_chars]
    consumed = len(decoded.encode("utf-8", errors="surrogateescape"))
    return normalize_output_text(decoded), consumed


def is_output_byte_boundary(data: bytes, position: int) -> bool:
    decoder = create_output_decoder()
    decoder.decode(data[:position], final=False)
    pending, _state = decoder.getstate()
    if not pending or position == len(data):
        return True
    expected = 2 if pending[0] < 0xE0 else 3 if pending[0] < 0xF0 else 4
    sequence = pending + data[position : position + expected - len(pending)]
    try:
        sequence.decode("utf-8", errors="strict")
    except UnicodeDecodeError:
        return True
    return False
