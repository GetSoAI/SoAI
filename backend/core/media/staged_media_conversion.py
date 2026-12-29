"""SoAI - Staged image and audio conversion entry points [backend/core/media/staged_media_conversion.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from functools import partial
from typing import TYPE_CHECKING

from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exceptions import ValidationError
from core.files.conversion_staging import (
    ConvertedFile,
    open_reserved_conversion_output,
    scoped_file_conversion,
)
from core.media.audio_conversion import convert_audio
from core.media.audio_encoding import AUDIO_FORMATS, audio_encoding_profile
from core.media.image_contracts import IMAGE_CONTENT_TYPES
from core.media.image_conversion import convert_image
from core.validation.strict_numbers import (
    require_non_negative_int_strict,
    require_positive_int_strict,
)

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable
    from contextlib import AbstractAsyncContextManager

    from core.concurrency.deadlines import MonotonicDeadline
    from core.concurrency.protocols import CancellationTokenProtocol
    from core.files.conversion_staging import ConversionResources, ConversionStageWriter
    from core.media.audio_encoding import AudioEncoding, AudioFormat
    from core.media.conversion_geometry import ConversionGeometry
    from core.media.image_encoding import ImageEncodedFormat

__all__ = ("convert_audio_file", "convert_image_file")


async def _prepare_media(
    scratch: str,
    *,
    convert: Callable[[ConversionStageWriter], Awaitable[tuple[int, bool]]],
    suffix: str,
    content_type: str,
    maximum_output_bytes: int,
    resources: ConversionResources,
    deadline: MonotonicDeadline,
) -> ConvertedFile:
    async with open_reserved_conversion_output(
        scratch,
        suffix,
        maximum_bytes=maximum_output_bytes,
        storage=resources.storage,
        pool=resources.pool,
        deadline=deadline,
    ) as (output, path):
        size, metadata_changed = await convert(output)
        return ConvertedFile(path, size, content_type, metadata_changed=metadata_changed)


def convert_image_file(
    source_descriptor: int,
    *,
    content_type: ImageEncodedFormat,
    maximum_input_bytes: int,
    maximum_decoded_pixels: int,
    maximum_output_bytes: int,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
    resources: ConversionResources,
    resize: ConversionGeometry | None = None,
    quality: int | None = None,
    allow_metadata_loss: bool = True,
) -> AbstractAsyncContextManager[ConvertedFile]:
    require_positive_int_strict(
        maximum_output_bytes, error_message="Image output limit must be positive."
    )

    if content_type not in IMAGE_CONTENT_TYPES:
        raise ValidationError("The target image format is unsupported.")
    descriptor = require_non_negative_int_strict(
        source_descriptor, error_message="Image conversion requires a readable descriptor."
    )

    async def write(output: ConversionStageWriter) -> tuple[int, bool]:
        result = await run_joined_thread_call(
            partial(
                convert_image,
                descriptor,
                content_type=content_type,
                maximum_input_bytes=maximum_input_bytes,
                maximum_decoded_pixels=maximum_decoded_pixels,
                maximum_output_bytes=maximum_output_bytes,
                deadline=deadline,
                cancellation=cancellation,
                resize=resize,
                quality=quality,
                allow_metadata_loss=allow_metadata_loss,
            ),
            pool=resources.pool,
            admission_deadline=deadline,
            task_name="image-file-conversion",
            retain_resources_until_complete=True,
            preserve_cancellation_requests=True,
        )
        async with asyncio.timeout_at(deadline.deadline_monotonic):
            await output.write(result.payload)
            await output.verify_size()
        return output.size_bytes, result.metadata_changed

    suffix = f".{content_type.removeprefix('image/')}"
    return scoped_file_conversion(
        partial(
            _prepare_media,
            convert=write,
            suffix=suffix,
            content_type=content_type,
            maximum_output_bytes=maximum_output_bytes,
            resources=resources,
            deadline=deadline,
        ),
        resources=resources,
        cancellation=cancellation,
        deadline=deadline,
    )


def convert_audio_file(
    source_descriptor: int,
    *,
    input_format: AudioFormat,
    target_format: AudioFormat,
    prepare_encoding: Callable[[], Awaitable[tuple[AudioEncoding, bool]]],
    maximum_input_bytes: int,
    maximum_output_bytes: int,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
    resources: ConversionResources,
) -> AbstractAsyncContextManager[ConvertedFile]:
    if target_format not in AUDIO_FORMATS:
        raise ValidationError("The target audio format is unsupported.")
    require_positive_int_strict(
        maximum_output_bytes, error_message="Audio output limit must be positive."
    )
    profile = audio_encoding_profile(target_format)

    async def prepare(scratch: str) -> ConvertedFile:
        encoding, metadata_changed = await prepare_encoding()
        if encoding.format != target_format:
            raise ValidationError("Audio encoding changed the requested format.")

        async def write(output: ConversionStageWriter) -> tuple[int, bool]:
            size = await convert_audio(
                source_descriptor,
                input_format=input_format,
                output=encoding,
                maximum_input_bytes=maximum_input_bytes,
                maximum_output_bytes=maximum_output_bytes,
                deadline=deadline,
                destination=output.handle,
                output_reservation=output.reservation,
                pool=resources.pool,
            )
            return size, metadata_changed

        return await _prepare_media(
            scratch,
            convert=write,
            suffix=profile.suffix,
            content_type=profile.content_type,
            maximum_output_bytes=maximum_output_bytes,
            resources=resources,
            deadline=deadline,
        )

    return scoped_file_conversion(
        prepare, resources=resources, cancellation=cancellation, deadline=deadline
    )
