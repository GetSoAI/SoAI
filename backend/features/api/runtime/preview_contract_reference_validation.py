"""SoAI - Strict preview reference validation helpers [backend/features/api/runtime/preview_contract_reference_validation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from asyncio import to_thread
from dataclasses import dataclass
from typing import TYPE_CHECKING
from urllib.parse import urlsplit, urlunsplit

from core.errors.exceptions import NotFoundError, SecurityError, ValidationError
from core.files.content_types import content_type_is_image
from core.files.path_policy import ensure_path_within_base, is_path_inside_directory
from core.network.urls import format_host_for_url, is_local_url, require_absolute_http_url

if TYPE_CHECKING:
    from typing import Literal

    from features.api.runtime.preview_contract_scope import ConversationPreviewScope

__all__ = (
    "FilePreviewIdentity",
    "resolve_file_preview_identity",
    "resolve_remote_preview_identity",
)


@dataclass(frozen=True, slots=True)
class FilePreviewIdentity:
    path: str
    type: Literal["folder", "image", "file"] | None = None


def resolve_remote_preview_identity(target: str) -> str | tuple[str, str]:
    try:
        url = require_absolute_http_url(target)
        parsed = urlsplit(url)
    except ValidationError:
        return ("invalid_remote_url", "Use a valid HTTPS URL as the remote preview target.")
    host = parsed.hostname
    if (
        not host
        or parsed.username is not None
        or any(
            not character.isprintable() or character.isspace() or character in "<>\\"
            for character in url
        )
        or "%" in host
    ):
        return ("invalid_remote_url", "Use a valid HTTPS URL as the remote preview target.")
    if parsed.scheme != "https":
        return ("invalid_remote_url", "Remote preview targets must use HTTPS.")
    if is_local_url(url):
        return (
            "invalid_remote_url",
            "Remote preview targets cannot point to a local network address.",
        )
    netloc = format_host_for_url(host)
    if parsed.port not in {None, 443}:
        netloc = f"{netloc}:{parsed.port}"
    return urlunsplit(("https", netloc, parsed.path or "/", parsed.query, ""))


async def resolve_file_preview_identity(
    scope: ConversationPreviewScope,
    *,
    reference_type: str,
    target: str,
    require_metadata: bool = False,
) -> FilePreviewIdentity | tuple[str, str]:
    normalized_target = target.strip()
    reason_code = (
        "invalid_absolute_path_reference"
        if reference_type == "absolute_path"
        else "invalid_virtual_path_reference"
    )
    if not normalized_target or "\x00" in normalized_target:
        return reason_code, f'The {reference_type} reference "{target}" is invalid.'
    try:
        if reference_type == "absolute_path":
            if not os.path.isabs(normalized_target):
                return (
                    reason_code,
                    f'The absolute_path reference "{target}" must be an absolute path.',
                )
            ensure_path_within_base(
                scope.effective_root_real,
                normalized_target,
                description="Absolute preview path",
                error_cls=SecurityError,
            )
            virtual_path = scope.user_root_scope.to_virtual_path(normalized_target)
        else:
            if (
                scope.user_root_scope.root_path != os.path.sep
                and os.path.isabs(normalized_target)
                and is_path_inside_directory(scope.user_root_scope.root_path, normalized_target)
            ):
                return (
                    reason_code,
                    f'The virtual_path reference "{target}" is a host path. Use absolute_path for that path.',
                )
            virtual_path = normalized_target
        resolved_path = await to_thread(
            scope.file_explorer_core.resolve_real_path, scope.user_root_scope, virtual_path
        )
        if require_metadata:
            metadata = await scope.file_explorer_core.get_metadata(
                scope.user_root_scope, virtual_path, include_hash=False
            )
            path_identity = os.path.normcase(resolved_path)
            if metadata.is_directory:
                return FilePreviewIdentity(path_identity, "folder")
            media_type: Literal["image", "file"] = (
                "image" if content_type_is_image(metadata.mime_type) else "file"
            )
            return FilePreviewIdentity(path_identity, media_type)
    except SecurityError:
        return (
            reason_code,
            f'The {reference_type} reference "{target}" is outside the allowed files root or is restricted.',
        )
    except ValidationError:
        return reason_code, f'The {reference_type} reference "{target}" is invalid.'
    except NotFoundError:
        return (
            reason_code,
            f'The {reference_type} reference "{target}" did not resolve to an existing file or folder.',
        )
    return FilePreviewIdentity(os.path.normcase(resolved_path))
