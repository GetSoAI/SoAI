"""SoAI - Shared staged media upload validation [backend/core/files/staged_media_validation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass

from core.errors.exceptions import ValidationError
from core.files.content_types import normalize_content_type
from core.files.upload_size_validation import ensure_staged_size_matches_declared
from core.files.upload_validation import normalize_non_negative_size_strict
from core.filesystem.open_files import open_binary

__all__ = (
    "StagedMediaPolicy",
    "ValidatedStagedMedia",
    "validate_staged_media_upload",
)


@dataclass(frozen=True, slots=True)
class StagedMediaPolicy:
    label: str
    extensions_by_content_type: tuple[tuple[str, tuple[str, ...]], ...]
    detect_signature: Callable[[bytes], tuple[bool, str | None]]
    prefix_bytes: int


@dataclass(frozen=True, slots=True)
class ValidatedStagedMedia:
    extension: str
    detected_content_type: str
    size_bytes: int


def _allowed_extensions(policy: StagedMediaPolicy) -> tuple[str, ...]:
    return tuple(
        extension for _, extensions in policy.extensions_by_content_type for extension in extensions
    )


def _allowed_content_types(policy: StagedMediaPolicy) -> tuple[str, ...]:
    return tuple(content_type for content_type, _ in policy.extensions_by_content_type)


def _extensions_for_content_type(policy: StagedMediaPolicy, content_type: str) -> tuple[str, ...]:
    for candidate, extensions in policy.extensions_by_content_type:
        if candidate == content_type:
            return extensions
    return ()


def _extract_extension(filename: str, policy: StagedMediaPolicy) -> str | None:
    extension = os.path.splitext(filename)[1].lower()
    if not extension:
        return None
    allowed_extensions = _allowed_extensions(policy)
    if extension not in allowed_extensions:
        raise ValidationError(
            f"Invalid file extension '{extension}'. Allowed: {', '.join(allowed_extensions)}",
        )
    return extension


def _validate_declared_content_type(
    content_type: str | None, policy: StagedMediaPolicy
) -> str | None:
    if content_type is None:
        return None
    normalized_content_type = normalize_content_type(content_type)
    if not normalized_content_type:
        return None
    allowed_content_types = _allowed_content_types(policy)
    if normalized_content_type not in allowed_content_types:
        raise ValidationError(
            f"Invalid content type '{content_type}'. Allowed: {', '.join(allowed_content_types)}",
        )
    return normalized_content_type


def _read_file_prefix(file_path: str, *, byte_count: int) -> bytes:
    with open_binary(file_path, mode="rb") as file_handle:
        return file_handle.read(byte_count)


def validate_staged_media_upload(
    *,
    policy: StagedMediaPolicy,
    staged_file_path: str,
    original_filename: str,
    content_type: str | None,
    declared_size_bytes: int | None,
    max_size_bytes: int,
) -> ValidatedStagedMedia:
    normalized_max_size_bytes = normalize_non_negative_size_strict(
        max_size_bytes,
        field_name="max_size_bytes",
    )
    if normalized_max_size_bytes is None or normalized_max_size_bytes <= 0:
        raise ValidationError("max_size_bytes must be > 0.")
    extension_from_name = _extract_extension(original_filename, policy)
    normalized_content_type = _validate_declared_content_type(content_type, policy)
    normalized_declared_size = normalize_non_negative_size_strict(
        declared_size_bytes,
        field_name="declared_size_bytes",
    )
    if (
        normalized_declared_size is not None
        and normalized_declared_size > normalized_max_size_bytes
    ):
        raise ValidationError(
            f"File size of {normalized_declared_size / 1024 / 1024:.2f}MB exceeds the limit of {normalized_max_size_bytes / 1024 / 1024:.2f}MB.",
        )
    try:
        size_bytes = int(os.path.getsize(staged_file_path))
    except OSError as exception:
        raise ValidationError(
            f"Failed to read staged {policy.label} size: {exception}",
        ) from exception
    ensure_staged_size_matches_declared(
        declared_size=normalized_declared_size,
        staged_size=size_bytes,
    )
    if size_bytes > normalized_max_size_bytes:
        raise ValidationError(
            f"File size of {size_bytes / 1024 / 1024:.2f}MB exceeds the limit of {normalized_max_size_bytes / 1024 / 1024:.2f}MB.",
        )
    try:
        prefix = _read_file_prefix(staged_file_path, byte_count=policy.prefix_bytes)
    except OSError as exception:
        raise ValidationError(
            f"Failed to read staged {policy.label} content: {exception}",
        ) from exception
    is_valid_signature, detected_content_type = policy.detect_signature(prefix)
    if not is_valid_signature or detected_content_type is None:
        raise ValidationError(
            f"File does not appear to be a valid {policy.label} (magic byte signature mismatch).",
        )
    allowed_extensions = _extensions_for_content_type(policy, detected_content_type)
    if not allowed_extensions:
        raise ValidationError(
            f"Unsupported detected {policy.label} MIME type '{detected_content_type}'.",
        )
    if extension_from_name is not None and extension_from_name not in allowed_extensions:
        raise ValidationError(
            f"File extension mismatch: filename extension '{extension_from_name}' is incompatible with detected type '{detected_content_type}'.",
        )
    if normalized_content_type is not None and detected_content_type != normalized_content_type:
        raise ValidationError(
            f"Content type mismatch: declared '{normalized_content_type}', detected '{detected_content_type}'.",
        )
    return ValidatedStagedMedia(
        extension=allowed_extensions[0],
        detected_content_type=detected_content_type,
        size_bytes=size_bytes,
    )
