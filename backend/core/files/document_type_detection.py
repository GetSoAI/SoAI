"""SoAI - Document type detection helpers [backend/core/files/document_type_detection.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from typing import TYPE_CHECKING

from core.files.descriptor_reading import read_descriptor_at
from core.files.image_candidates import is_supported_image_candidate
from core.files.mime_detection import detect_mime_type
from core.filesystem.open_files import open_binary
from core.media_preview.media_preview_classification import mime_for_extension
from core.validation.strings import coerce_optional_trimmed_str

if TYPE_CHECKING:
    from core.types.json import JSONDict

__all__ = (
    "detect_mime_from_descriptor",
    "detect_mime_from_path",
    "extract_extension",
    "is_image_type",
    "recognize_mp4_mime_from_probe",
)

_MIME_SAMPLE_BYTES: int = 8192
_MP4_MAJOR_BRANDS: frozenset[str] = frozenset(
    (
        "isom",
        "iso2",
        "iso3",
        "iso4",
        "iso5",
        "iso6",
        "iso7",
        "iso8",
        "iso9",
        "mp41",
        "mp42",
        "avc1",
        "dash",
        "m4v",
    ),
)


def extract_extension(file_path: str) -> str:
    _, extension = os.path.splitext(str(file_path or ""))
    if extension.startswith("."):
        return extension[1:].strip().lower()
    return extension.strip().lower()


def detect_mime_from_path(file_path: str) -> str:
    try:
        with open_binary(file_path, mode="rb") as handle:
            sample = handle.read(_MIME_SAMPLE_BYTES)
    except OSError:
        sample = b""
    return (detect_mime_type(sample, filename=os.path.basename(file_path)) or "").strip()


def detect_mime_from_descriptor(
    descriptor: int, file_path: str, *, signature_only: bool = False
) -> str:
    sample = read_descriptor_at(descriptor, _MIME_SAMPLE_BYTES, 0)
    filename = None if signature_only else os.path.basename(file_path)
    return (detect_mime_type(sample, filename=filename) or "").strip()


def is_image_type(detected_mime: str, extension: str) -> bool:
    return is_supported_image_candidate(path=f"candidate.{extension}", content_type=detected_mime)


def recognize_mp4_mime_from_probe(format_section: JSONDict) -> str | None:
    format_names = (coerce_optional_trimmed_str(format_section.get("format_name")) or "").split(",")
    tags = format_section.get("tags")
    major_brand = (
        coerce_optional_trimmed_str(tags.get("major_brand")) if isinstance(tags, dict) else None
    )
    if "mp4" not in format_names or major_brand is None:
        return None
    if major_brand.lower() not in _MP4_MAJOR_BRANDS:
        return None
    return mime_for_extension(".mp4")
