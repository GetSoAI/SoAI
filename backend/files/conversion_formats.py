"""SoAI - File conversion format pairs and workspace naming [backend/files/conversion_formats.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from functools import cache
from types import MappingProxyType
from typing import TYPE_CHECKING, Literal

from core.errors.exceptions import ValidationError
from core.files.document_type_detection import extract_extension
from core.files.upload_relative_paths import normalize_batch_upload_relative_path
from core.media.audio_encoding import AUDIO_FORMATS
from files.parsers.document_conversion_formats import (
    OFFICE_REFLOW_DOCUMENT_EXTENSIONS,
    document_target_content_type,
    document_text_source_extensions,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

    type ConversionFamily = Literal[
        "archive",
        "audio",
        "data",
        "document",
        "document_image",
        "image",
        "original",
        "subtitle",
        "video",
        "video_subtitle",
    ]

__all__ = (
    "ConversionPair",
    "capability_targets",
    "detected_conversion_format",
    "normalize_conversion_target",
    "resolve_conversion_destination",
    "resolve_conversion_pair",
    "source_format_for_name",
    "source_conversion_targets",
)

_ARCHIVES = ("zip", "tar", "tar_gz", "tar_zst")
_COMPRESSIONS = ("gzip", "zstd")
_DATA = ("csv", "tsv", "json", "jsonl", "yaml")
_WORKBOOKS = ("xlsx", "ods")
_IMAGES = ("jpeg", "png", "webp")
_VIDEO = ("mp4", "mov", "mkv", "webm")
_SUBTITLES = ("srt", "vtt")
_SIGNATURES = (
    ("application/pdf", "pdf"),
    ("application/zip", "zip"),
    ("application/x-gzip", "gzip"),
    ("application/zstd", "zstd"),
    ("audio/wav", "wav"),
    ("audio/flac", "flac"),
    ("audio/mpeg", "mp3"),
    ("audio/ogg", "ogg"),
    ("image/jpeg", "jpeg"),
    ("image/png", "png"),
    ("image/webp", "webp"),
    ("video/mp4", "mp4"),
    ("video/quicktime", "mov"),
    ("video/webm", "webm"),
    ("video/x-matroska", "mkv"),
)


@dataclass(frozen=True, slots=True)
class ConversionPair:
    family: ConversionFamily
    source: str
    target: str
    output_suffix: str


@cache
def capability_targets() -> Mapping[str, tuple[str, ...]]:
    targets: dict[str, tuple[str, ...]] = {}
    for group in (_ARCHIVES, _DATA, _IMAGES, AUDIO_FORMATS, _SUBTITLES):
        targets.update(
            {source: tuple(target for target in group if target != source) for source in group}
        )
    targets.update({source: _IMAGES for source in _IMAGES})
    for source in _DATA:
        targets[source] += _WORKBOOKS
    for source in _VIDEO:
        targets[source] = ("mp4", "webm", *_SUBTITLES)
    for source in document_text_source_extensions():
        targets[source] = ("txt",)
    for source in OFFICE_REFLOW_DOCUMENT_EXTENSIONS:
        targets[source] += ("html", "markdown", "pdf")
    for source in _WORKBOOKS:
        targets[source] = ("txt", *_DATA, *(target for target in _WORKBOOKS if target != source))
    targets["pdf"] = ("txt", *_IMAGES)
    targets.update(
        {
            "html": ("markdown", "pdf"),
            "markdown": ("html", "pdf"),
            "ipynb": ("markdown",),
            "binary": _COMPRESSIONS,
            "gzip": ("binary", "zstd"),
            "zstd": ("binary", "gzip"),
        }
    )
    return MappingProxyType(
        {
            source: tuple(
                dict.fromkeys(
                    (*supported, *(() if _is_archive_source(source) else _COMPRESSIONS), "original")
                )
            )
            for source, supported in targets.items()
        }
    )


def source_format_for_name(source_name: str) -> str:
    lower_name = source_name.casefold()
    if lower_name.endswith((".tar.gz", ".tgz")):
        return "tar_gz"
    if lower_name.endswith((".tar.zst", ".tzst")):
        return "tar_zst"
    extension = extract_extension(source_name)
    match extension:
        case "jpg":
            return "jpeg"
        case "gz":
            return "gzip"
        case "zst":
            return "zstd"
        case "md":
            return "markdown"
        case "yml":
            return "yaml"
        case "htm" | "xhtml":
            return "html"
        case _:
            return extension


def normalize_conversion_target(target: str) -> str:
    normalized = target.strip().lower()
    if re.fullmatch(r"[a-z0-9_]{1,16}|tar\.(?:gz|zst)", normalized) is None:
        raise ValidationError("Choose a supported conversion format.")
    return source_format_for_name(f"converted.{normalized}")


def detected_conversion_format(source_name: str, content_type: str) -> str:
    named = source_format_for_name(source_name)
    if content_type == "application/zip" and named in (
        "docx",
        "xlsx",
        "pptx",
        "odt",
        "ods",
        "odp",
        "epub",
    ):
        return named
    if (content_type, named) in (
        ("application/x-gzip", "tar_gz"),
        ("application/zstd", "tar_zst"),
    ):
        return named
    if named in _VIDEO and content_type in ("video/mp4", "video/quicktime"):
        return named if named in ("mp4", "mov") else dict(_SIGNATURES)[content_type]
    return dict(_SIGNATURES).get(content_type, named or "binary")


def source_conversion_targets(source_format: str) -> tuple[str, ...]:
    return capability_targets().get(source_format, ("original", *_COMPRESSIONS))


def _target_suffix(target: str, source_name: str) -> str:
    match target:
        case "gzip":
            return ".gz"
        case "zstd":
            return ".zst"
        case "tar_gz":
            return ".tar.gz"
        case "tar_zst":
            return ".tar.zst"
        case "markdown":
            return ".md"
        case "jpeg":
            return ".jpeg"
        case "binary":
            unwrapped = os.path.splitext(source_name)[0]
            return os.path.splitext(unwrapped)[1] or ".bin"
        case _:
            return f".{target}"


def _is_archive_source(source: str) -> bool:
    return source in (*_ARCHIVES, *_COMPRESSIONS)


def _family(source: str, target: str, source_name: str) -> ConversionFamily:
    if _is_archive_source(source) or target in _COMPRESSIONS:
        return "archive"
    if source in _DATA or (source in _WORKBOOKS and target in (*_DATA, *_WORKBOOKS)):
        return "data"
    if source == "pdf" and target in _IMAGES:
        return "document_image"
    if source in _IMAGES:
        return "image"
    if source in AUDIO_FORMATS:
        return "audio"
    if source in _VIDEO:
        return "video_subtitle" if target in _SUBTITLES else "video"
    if source in _SUBTITLES:
        return "subtitle"
    match target:
        case "html" | "markdown" | "pdf" | "txt":
            document_target_content_type(extract_extension(source_name), target)
            return "document"
        case _:
            raise ValidationError("The requested source and target format pair is unsupported.")


def resolve_conversion_pair(
    source_name: str, target_format: str, *, source_format: str | None = None
) -> ConversionPair:
    source = source_format or source_format_for_name(source_name)
    target = target_format
    if target == "original":
        suffix = (
            _target_suffix(source, source_name)
            if source in ("tar_gz", "tar_zst")
            else os.path.splitext(source_name)[1].lower() or ".bin"
        )
        return ConversionPair("original", source, target, suffix)
    if target not in source_conversion_targets(source):
        raise ValidationError("The requested source and target format pair is unsupported.")
    effective_name = source_name if source != "pdf" else "source.pdf"
    return ConversionPair(
        _family(source, target, effective_name), source, target, _target_suffix(target, source_name)
    )


def resolve_conversion_destination(
    relative_source: str, requested: str | None, pair: ConversionPair
) -> str:
    if requested is not None:
        if not requested.casefold().endswith(pair.output_suffix) and (
            pair.target == "binary" or source_format_for_name(requested) != pair.target
        ):
            raise ValidationError("The destination extension must match the target format.")
        return f"/{requested}"
    if pair.source == "binary" or (
        pair.family == "archive" and not _is_archive_source(pair.source)
    ):
        stem = relative_source
    elif pair.source in ("tar_gz", "tar_zst") and relative_source.casefold().endswith(
        (".tar.gz", ".tar.zst")
    ):
        stem = os.path.splitext(os.path.splitext(relative_source)[0])[0]
    elif pair.target == "binary" and relative_source.casefold().endswith(pair.output_suffix):
        stem = os.path.splitext(relative_source)[0]
    elif pair.target == "binary":
        stem = os.path.splitext(os.path.splitext(relative_source)[0])[0]
    else:
        stem = os.path.splitext(relative_source)[0]
    if (stem + pair.output_suffix).casefold() == relative_source.casefold():
        stem += "-converted"
    return f"/{normalize_batch_upload_relative_path(stem + pair.output_suffix)}"
