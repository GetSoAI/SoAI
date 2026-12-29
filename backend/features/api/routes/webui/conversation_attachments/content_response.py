"""SoAI - WebUI conversation attachment content response helpers [backend/features/api/routes/webui/conversation_attachments/content_response.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from typing import TYPE_CHECKING

from starlette.responses import JSONResponse, Response

from core.concurrency.deadlines import deadline_after
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.files.content_blocks import read_content_at
from core.files.content_errors import FileContentChangedError
from core.files.file_mime_metadata import (
    MIME_SAMPLE_BYTES,
    resolve_file_content_type,
    resolve_file_preview_type,
)
from core.files.text_decoding import (
    AmbiguousTextEncodingError,
    BinaryContentError,
    UnsupportedTextEncodingError,
    decode_text_preview,
)
from core.media_preview.media_preview_classification import classify_mime_type_for_file_preview
from core.timing.constants import INTERACTIVE_TIMEOUT_SEC
from core.types.json import JSONDict
from features.api.routes.webui.descriptor_content_response import (
    open_descriptor_metadata_response,
    open_descriptor_streaming_response,
    open_descriptor_thumbnail_response,
    read_descriptor_range_header,
)

if TYPE_CHECKING:
    from starlette.datastructures import Headers

    from core.concurrency.bounded_blocking import BoundedBlockingPool
    from core.concurrency.deadlines import MonotonicDeadline
    from core.config.protocols import ConfigProtocol
    from core.files.content_blocks import VerifiedContentBlocks

__all__ = (
    "read_verified_preview",
    "open_attachment_content_response",
    "resolve_attachment_thumbnail_limit",
)


def resolve_attachment_thumbnail_limit(
    config: ConfigProtocol, *, download: bool, thumbnail: bool
) -> int | None:
    if download or not thumbnail:
        return None
    return config.get_int("SERVER.WEBUI.PROVIDER_IMAGE.MAX_SOURCE_BYTES")


async def open_attachment_content_response(
    *,
    descriptor: int,
    size_bytes: int,
    filename: str,
    mime_type: str | None,
    download: bool,
    pool: BoundedBlockingPool,
    head_only: bool = False,
    preview: bool = False,
    windows_1252: bool = False,
    request_headers: Headers | None = None,
    verified_blocks: VerifiedContentBlocks | None = None,
    thumbnail_limit: int | None = None,
    deadline: MonotonicDeadline | None = None,
) -> Response:
    deadline = deadline or deadline_after(float(INTERACTIVE_TIMEOUT_SEC))
    if thumbnail_limit is not None:
        return await open_descriptor_thumbnail_response(
            descriptor=descriptor,
            filename=filename,
            maximum_bytes=thumbnail_limit,
            verified_blocks=verified_blocks,
            pool=pool,
            head_only=head_only,
            deadline=deadline,
        )
    transferred = False
    try:
        if (
            preview
            and not download
            and not head_only
            and request_headers is not None
            and "range" not in request_headers
        ):
            if verified_blocks is None:
                raise FileContentChangedError("Attachment verification is unavailable.")
            payload = await run_joined_thread_call(
                read_verified_preview,
                descriptor,
                verified_blocks,
                filename,
                windows_1252,
                pool=pool,
                task_name="attachment-preview",
                admission_deadline=deadline,
                retain_resources_until_complete=True,
            )
            return JSONResponse(payload, headers={"Cache-Control": "no-store"})
        sample = await run_joined_thread_call(
            read_content_at,
            descriptor,
            MIME_SAMPLE_BYTES,
            0,
            verified_blocks,
            task_name="attachment-mime-metadata",
            pool=pool,
            admission_deadline=deadline,
            retain_resources_until_complete=True,
        )
        effective_mime = resolve_file_content_type(sample, filename, mime_type)
        if head_only:
            response = open_descriptor_metadata_response(
                descriptor=descriptor,
                size_bytes=size_bytes,
                filename=filename,
                mime_type=effective_mime,
                download=download,
            )
        else:
            response = open_descriptor_streaming_response(
                descriptor=descriptor,
                size_bytes=size_bytes,
                filename=filename,
                mime_type=effective_mime,
                download=download,
                range_header=(
                    read_descriptor_range_header(request_headers)
                    if request_headers is not None
                    else None
                ),
                verified_blocks=verified_blocks,
            )
        transferred = True
        return response
    finally:
        if not transferred:
            os.close(descriptor)


def read_verified_preview(
    descriptor: int, blocks: VerifiedContentBlocks, filename: str, windows_1252: bool
) -> JSONDict:
    limit = 262144
    raw = read_content_at(descriptor, min(blocks.size_bytes, limit), 0, blocks)
    sample = raw[:MIME_SAMPLE_BYTES]
    mime = resolve_file_preview_type(
        sample, filename, None, truncated=blocks.size_bytes > len(sample)
    )
    result: JSONDict = {"mime_type": mime, "size_bytes": blocks.size_bytes}
    if classify_mime_type_for_file_preview(mime) != "text":
        return result
    try:
        text = decode_text_preview(
            raw, truncated=blocks.size_bytes > limit, windows_1252=windows_1252
        )
    except (
        BinaryContentError,
        AmbiguousTextEncodingError,
        UnsupportedTextEncodingError,
    ) as exception:
        return {**result, "code": exception.code}
    return {**result, "text": text.content, "encoding": text.encoding, "truncated": text.truncated}
