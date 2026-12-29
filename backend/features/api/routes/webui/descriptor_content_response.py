"""SoAI - WebUI descriptor-backed content responses [backend/features/api/routes/webui/descriptor_content_response.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import io
import os
import re
from typing import TYPE_CHECKING, override

from anyio import CancelScope
from PIL import Image, ImageOps
from starlette.requests import ClientDisconnect
from starlette.responses import Response, StreamingResponse

from core.concurrency.joined_thread_call import run_joined_thread_call
from core.config.byte_sizes import MIB_BYTES
from core.errors.exceptions import StateError, ValidationError
from core.files.content_blocks import VerifiedDescriptorReader, read_content_at
from core.files.content_errors import FileContentChangedError
from core.files.content_hashing import CONTENT_HASH_BLOCK_BYTES
from core.files.content_verification import require_descriptor_snapshot_identity
from core.files.export import build_content_disposition_attachment, build_content_disposition_inline
from core.files.image_inspection import require_image_pixel_limit

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Callable

    from starlette.datastructures import Headers
    from starlette.types import Message, Receive, Scope, Send

    from core.concurrency.bounded_blocking import BoundedBlockingPool
    from core.concurrency.deadlines import MonotonicDeadline
    from core.files.content_blocks import VerifiedContentBlocks
    from core.files.file_identity import FileIdentity

__all__ = (
    "open_descriptor_streaming_response",
    "open_descriptor_metadata_response",
    "open_descriptor_thumbnail_response",
    "read_descriptor_range_header",
)

_STREAM_CHUNK_BYTES = MIB_BYTES
_THUMBNAIL_SIZE: tuple[int, int] = (160, 160)
_SINGLE_BYTE_RANGE_PATTERN = r"bytes=([0-9]*)-([0-9]*)"


def _headers(*, filename: str, download: bool, content_length: int) -> dict[str, str]:
    return {
        "Cache-Control": "no-store",
        "Pragma": "no-cache",
        "Content-Disposition": (
            build_content_disposition_attachment(filename)
            if download
            else build_content_disposition_inline(filename)
        ),
        "X-Content-Type-Options": "nosniff",
        "Content-Length": str(content_length),
    }


def _range_number(field: str, *, size_bytes: int) -> int:
    digits = field.lstrip("0")
    return size_bytes + 1 if len(digits) > len(str(size_bytes)) else int(digits or "0")


def read_descriptor_range_header(headers: Headers) -> str | None:
    ranges = headers.getlist("range")
    return ranges[0] if len(ranges) == 1 and "if-range" not in headers else None


def _byte_range(header: str | None, size_bytes: int) -> tuple[int, int] | None:
    match = (
        re.fullmatch(_SINGLE_BYTE_RANGE_PATTERN, header.strip(), re.IGNORECASE) if header else None
    )
    if match is None:
        return None
    start_text, end_text = match.groups()
    if not start_text and not end_text:
        return None
    if not start_text:
        suffix = _range_number(end_text, size_bytes=size_bytes)
        return max(0, size_bytes - suffix), size_bytes
    if end_text:
        significant_start = start_text.lstrip("0")
        significant_end = end_text.lstrip("0")
        if (len(significant_end), significant_end) < (len(significant_start), significant_start):
            return None
    start = _range_number(start_text, size_bytes=size_bytes)
    end = _range_number(end_text, size_bytes=size_bytes) if end_text else size_bytes
    return start, min(size_bytes, end + 1)


def _read_chunk(
    descriptor: int,
    count: int,
    offset: int,
    expected_identity: FileIdentity | None,
    verified_blocks: VerifiedContentBlocks | None,
) -> bytes:
    try:
        chunk = read_content_at(descriptor, count, offset, verified_blocks)
        require_descriptor_snapshot_identity(descriptor, expected_identity)
    except OSError as exception:
        raise StateError("Attachment content could not be read.") from exception
    if not chunk:
        raise FileContentChangedError("The attachment ended before its verified size.")
    return chunk


async def _iter_descriptor(
    descriptor: int,
    start: int,
    end: int,
    expected_identity: FileIdentity | None,
    verified_blocks: VerifiedContentBlocks | None,
) -> AsyncIterator[bytes]:
    offset = start
    while offset < end:
        chunk: bytes | None = None
        chunk_limit = _STREAM_CHUNK_BYTES
        if verified_blocks is not None:
            chunk_limit = CONTENT_HASH_BLOCK_BYTES - offset % CONTENT_HASH_BLOCK_BYTES
        with CancelScope(shield=True):
            chunk = await run_joined_thread_call(
                _read_chunk,
                descriptor,
                min(end - offset, chunk_limit),
                offset,
                expected_identity,
                verified_blocks,
                task_name="webui-content-read",
                retain_resources_until_complete=True,
            )
        if chunk is None:
            raise StateError("Attachment content read did not settle.")
        offset += len(chunk)
        yield chunk


class _DescriptorContentResponse(StreamingResponse):
    def __init__(
        self,
        descriptor: int,
        *,
        start: int,
        end: int,
        expected_identity: FileIdentity | None,
        verified_blocks: VerifiedContentBlocks | None,
        media_type: str,
        headers: dict[str, str],
        status_code: int,
        release: Callable[[], None] | None,
        send_timeout_sec: float | None,
        delivery_timeout_sec: float | None,
    ) -> None:
        super().__init__(
            _iter_descriptor(descriptor, start, end, expected_identity, verified_blocks),
            status_code=status_code,
            media_type=media_type,
            headers=headers,
        )
        self._descriptor = descriptor
        self._release = release
        self._send_timeout_sec = send_timeout_sec
        self._delivery_timeout_sec = delivery_timeout_sec

    @override
    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        async def send_with_timeout(message: Message) -> None:
            async with asyncio.timeout(self._send_timeout_sec):
                await send(message)

        try:
            if self._delivery_timeout_sec is None and self._send_timeout_sec is None:
                await super().__call__(scope, receive, send)
            else:
                try:
                    async with asyncio.timeout(self._delivery_timeout_sec):
                        await super().__call__(scope, receive, send_with_timeout)
                except TimeoutError as exception:
                    raise ClientDisconnect() from exception
        finally:
            try:
                os.close(self._descriptor)
            finally:
                if self._release is not None:
                    self._release()


def open_descriptor_streaming_response(
    *,
    descriptor: int,
    size_bytes: int,
    filename: str,
    mime_type: str,
    download: bool,
    range_header: str | None = None,
    expected_identity: FileIdentity | None = None,
    verified_blocks: VerifiedContentBlocks | None = None,
    release: Callable[[], None] | None = None,
    send_timeout_sec: float | None = None,
    delivery_timeout_sec: float | None = None,
) -> Response:
    selected = _byte_range(range_header, size_bytes)
    start, end = selected if selected is not None else (0, size_bytes)
    headers = _headers(filename=filename, download=download, content_length=max(0, end - start))
    headers["Accept-Ranges"] = "bytes"
    if selected is not None and start >= end:
        headers["Content-Range"] = f"bytes */{size_bytes}"
        response = Response(status_code=416, headers=headers)
        os.close(descriptor)
        return response
    if selected is not None:
        headers["Content-Range"] = f"bytes {start}-{end - 1}/{size_bytes}"
    return _DescriptorContentResponse(
        descriptor,
        start=start,
        end=end,
        expected_identity=expected_identity,
        verified_blocks=verified_blocks,
        status_code=206 if selected is not None else 200,
        release=release,
        send_timeout_sec=send_timeout_sec,
        delivery_timeout_sec=delivery_timeout_sec,
        media_type=mime_type,
        headers=headers,
    )


def open_descriptor_metadata_response(
    *, descriptor: int, size_bytes: int, filename: str, mime_type: str, download: bool
) -> Response:
    headers = _headers(filename=filename, download=download, content_length=size_bytes)
    headers["Accept-Ranges"] = "bytes"
    response = Response(media_type=mime_type, headers=headers)
    os.close(descriptor)
    return response


def _render_thumbnail(
    descriptor: int,
    maximum_bytes: int,
    expected_identity: FileIdentity | None,
    verified_blocks: VerifiedContentBlocks | None,
) -> bytes:
    try:
        if os.fstat(descriptor).st_size > maximum_bytes:
            raise ValidationError("Attachment exceeds the image preview byte limit.")
        maximum_pixels = Image.MAX_IMAGE_PIXELS
        if maximum_pixels is None or maximum_pixels <= 0:
            raise StateError("The image decoder pixel limit is unavailable.")
        with (
            (
                os.fdopen(descriptor, "rb", closefd=False)
                if verified_blocks is None
                else io.BufferedReader(VerifiedDescriptorReader(descriptor, verified_blocks))
            ) as handle,
            Image.open(handle) as opened,
        ):
            require_image_pixel_limit(opened, maximum_pixels)
            with ImageOps.exif_transpose(opened) as normalized:
                normalized.thumbnail(_THUMBNAIL_SIZE)
                with normalized.convert("RGBA") as thumbnail, io.BytesIO() as output:
                    thumbnail.save(output, format="PNG", optimize=True)
                    content = output.getvalue()
        require_descriptor_snapshot_identity(descriptor, expected_identity)
        return content
    except (Image.DecompressionBombError, OSError) as exception:
        raise ValidationError(
            "Attachment cannot be decoded within the image preview limits."
        ) from exception


async def open_descriptor_thumbnail_response(
    *,
    descriptor: int,
    filename: str,
    maximum_bytes: int,
    pool: BoundedBlockingPool,
    expected_identity: FileIdentity | None = None,
    verified_blocks: VerifiedContentBlocks | None = None,
    head_only: bool = False,
    deadline: MonotonicDeadline | None = None,
) -> Response:
    try:
        content = await run_joined_thread_call(
            _render_thumbnail,
            descriptor,
            maximum_bytes,
            expected_identity,
            verified_blocks,
            task_name="webui-content-thumbnail",
            admission_deadline=deadline,
            pool=pool,
            retain_resources_until_complete=True,
        )
        return Response(
            content=b"" if head_only else content,
            media_type="image/png",
            headers=_headers(filename=filename, download=False, content_length=len(content)),
        )
    finally:
        os.close(descriptor)
