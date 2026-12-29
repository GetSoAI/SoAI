"""SoAI - Direct attachment upload metadata [backend/core/attachments/direct_upload_metadata.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
import re
from typing import TYPE_CHECKING

from core.errors.exceptions import ConflictError, ValidationError
from core.files.content_types import normalize_content_type
from core.files.operations import secure_filename
from core.validation.integers import is_strict_int
from core.validation.strings import require_bounded_trimmed_text

if TYPE_CHECKING:
    from core.types.json import JSONDict

__all__ = (
    "ensure_existing_direct_upload_matches",
    "normalize_direct_upload_declared_size",
    "normalize_direct_upload_mime_type",
    "matches_released_upload_filename",
    "require_direct_upload_client_id",
    "resolve_direct_upload_display_name",
    "resolve_direct_upload_preview_type",
)


def require_direct_upload_client_id(value: str) -> str:
    return require_bounded_trimmed_text(
        value,
        type_message="client_attachment_id must be a string.",
        empty_message="client_attachment_id is required.",
        max_length=128,
        max_length_message="client_attachment_id is too long.",
        nul_message="client_attachment_id must not contain NUL bytes.",
    )


def resolve_direct_upload_display_name(
    display_name: str,
    source_filename: str | None,
) -> str:
    candidate = display_name.strip() if isinstance(display_name, str) else ""
    if not candidate and isinstance(source_filename, str):
        candidate = source_filename.strip()
    if (
        not candidate
        or len(candidate) > 512
        or candidate in {".", ".."}
        or any(character in candidate for character in ("/", "\\", ":"))
        or any(
            ord(character) < 32
            or 127 <= ord(character) <= 159
            or 0xD800 <= ord(character) <= 0xDFFF
            for character in candidate
        )
    ):
        raise ValidationError("display_name is invalid.")
    return candidate


def matches_released_upload_filename(stored_filename: str, display_name: str) -> bool:
    legacy_filename = secure_filename(display_name, empty_name="")
    if legacy_filename:
        return stored_filename == legacy_filename
    return re.fullmatch(r"file_[0-9a-f]{12}", stored_filename) is not None


def ensure_existing_direct_upload_matches(
    existing: JSONDict,
    *,
    filename: str,
    mime_type: str,
    size_bytes: int | None,
) -> None:
    if size_bytes is None:
        raise ValidationError("Upload size is required for idempotent attachment replay.")
    preview_type = resolve_direct_upload_preview_type(filename, mime_type)
    if (
        existing.get("filename") == filename
        and existing.get("mime_type") == mime_type
        and existing.get("size_bytes") == size_bytes
        and existing.get("preview_type") == preview_type
    ):
        return
    raise ConflictError("Attachment upload idempotency conflict.")


def normalize_direct_upload_declared_size(value: int | None) -> int | None:
    if not is_strict_int(value) or value < 0:
        return None
    return value


def normalize_direct_upload_mime_type(content_type: str | None) -> str:
    return normalize_content_type(content_type) or "application/octet-stream"


def resolve_direct_upload_preview_type(filename: str, mime_type: str) -> str:
    normalized_mime = mime_type.strip().lower()
    extension = os.path.splitext(filename)[1].lower().lstrip(".")
    if normalized_mime.startswith("image/"):
        return "image"
    if normalized_mime.startswith("audio/"):
        return "audio"
    if normalized_mime.startswith("video/"):
        return "video"
    if normalized_mime.startswith("text/"):
        return "text"
    if extension in {
        "pdf",
        "doc",
        "docx",
        "odt",
        "rtf",
        "md",
        "csv",
        "json",
        "html",
        "xml",
    }:
        return "document"
    return "file"
