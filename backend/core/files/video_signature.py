"""SoAI - Video file signature validation using container headers [backend/core/files/video_signature.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

__all__ = (
    "VIDEO_EXTENSIONS_BY_CONTENT_TYPE",
    "validate_video_signature",
)

VIDEO_EXTENSIONS_BY_CONTENT_TYPE: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("video/mp4", (".mp4",)),
    ("video/webm", (".webm",)),
)

_MP4_VIDEO_BRANDS: frozenset[bytes] = frozenset(
    (
        b"isom",
        b"iso2",
        b"iso3",
        b"iso4",
        b"iso5",
        b"iso6",
        b"mp41",
        b"mp42",
        b"avc1",
        b"dash",
        b"mmp4",
        b"M4V ",
    ),
)
_EBML_MAGIC = b"\x1aE\xdf\xa3"
_WEBM_DOCTYPE = b"\x42\x82\x84webm"


def validate_video_signature(first_bytes: bytes) -> tuple[bool, str | None]:
    if (
        len(first_bytes) >= 12
        and first_bytes[4:8] == b"ftyp"
        and first_bytes[8:12] in _MP4_VIDEO_BRANDS
    ):
        return (True, "video/mp4")
    if first_bytes.startswith(_EBML_MAGIC) and _WEBM_DOCTYPE in first_bytes:
        return (True, "video/webm")
    return (False, None)
