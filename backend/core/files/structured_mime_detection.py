"""SoAI - Bounded structured text MIME inspection [backend/core/files/structured_mime_detection.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import io
from xml.etree.ElementTree import ParseError

from defusedxml.common import DefusedXmlException
from defusedxml.ElementTree import iterparse

from core.serialization.json_parsing import MAX_JSON_NESTING_DEPTH, parse_strict_json

__all__ = ("looks_like_json", "looks_like_svg")

_MAX_SAMPLE_BYTES = 8192


def looks_like_json(data: bytes) -> bool:
    sample = data[:_MAX_SAMPLE_BYTES].lstrip()
    if not sample.startswith((b"{", b"[")):
        return False
    try:
        parse_strict_json(sample, max_depth=MAX_JSON_NESTING_DEPTH, strict_utf8=True)
    except ValueError:
        return False
    return True


def looks_like_svg(data: bytes) -> bool:
    sample = data[:_MAX_SAMPLE_BYTES].strip()
    if not sample.startswith(b"<"):
        return False
    try:
        parser = iterparse(
            io.BytesIO(sample),
            events=("start",),
            forbid_dtd=True,
            forbid_entities=True,
            forbid_external=True,
        )
        _event, root = next(parser)
    except (ParseError, DefusedXmlException, ValueError, StopIteration):
        return False
    return root.tag in {"svg", "{http://www.w3.org/2000/svg}svg"}
