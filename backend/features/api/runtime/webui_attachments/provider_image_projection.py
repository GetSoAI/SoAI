"""SoAI - WebUI attachment provider image shaping [backend/features/api/runtime/webui_attachments/provider_image_projection.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING

from core.concurrency.cancellation import CancellationToken
from core.concurrency.deadlines import deadline_after
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.config.byte_sizes import MIB_BYTES
from core.errors.exceptions import SoAIError
from core.errors.public_projection import project_public_error
from core.files.content_verification import require_descriptor_snapshot_identity
from core.files.descriptor_reading import read_descriptor_at
from core.files.file_identity import FileIdentity
from core.files.inline_image_preparation import prepare_inline_image_for_prompt_relay
from core.media.vision_encoded_allowance import record_vision_encoded_allowance
from core.media.vision_image_contracts import (
    VisionPreparationOptions,
    vision_encoding_formats,
)
from core.media.vision_image_policy import (
    build_prepared_vision_policies,
    register_prepared_vision_policies,
)
from core.media.vision_preparation_async import prepare_vision_image_async
from core.serialization.base64_values import encode_base64_ascii
from core.types.json import JSONDict

if TYPE_CHECKING:
    from core.config.protocols import ConfigProtocol
    from core.media.image_encoding import ImageEncodedFormat
    from core.media.vision_animation_budget import VisionAnimationBudget
    from core.media.vision_image_contracts import PreparedVisionImage
    from core.media.vision_image_policy import VisionImagePolicy
    from core.media.vision_preparation_async import VisionPreparationResources
    from core.runtime.request_context import RequestContext

__all__ = (
    "ProviderImageProjection",
    "project_descriptor_image_for_provider",
    "provider_image_source_byte_limit",
    "provider_image_encoded_char_limit",
    "shape_descriptor_image_for_provider",
)

_MAX_SOURCE_BYTES_KEY = "SERVER.WEBUI.PROVIDER_IMAGE.MAX_SOURCE_BYTES"
_MAX_PIXELS_KEY = "SERVER.WEBUI.PROVIDER_IMAGE.MAX_PIXELS"
_JPEG_QUALITY_KEY = "SERVER.WEBUI.PROVIDER_IMAGE.JPEG_QUALITY"
_MAX_ENCODED_CHARS_KEY = "SERVER.WEBUI.PROVIDER_IMAGE.MAX_ENCODED_CHARS"


@dataclass(frozen=True, slots=True)
class ProviderImageProjection:
    parts: tuple[JSONDict, ...]
    failure_reason: str | None
    vision_policies: tuple[VisionImagePolicy, ...] = ()


def provider_image_source_byte_limit(config: ConfigProtocol) -> int:
    return max(1, config.get_int(_MAX_SOURCE_BYTES_KEY))


def provider_image_encoded_char_limit(config: ConfigProtocol) -> int:
    return max(4, config.get_int(_MAX_ENCODED_CHARS_KEY))


def _read_descriptor_limited(descriptor: int, *, max_bytes: int) -> bytes | None:
    identity = FileIdentity.from_stat(os.fstat(descriptor))
    chunks: list[bytes] = []
    total = 0
    offset = 0
    while total <= max_bytes:
        chunk = read_descriptor_at(descriptor, min(MIB_BYTES, max_bytes + 1 - total), offset)
        if not chunk:
            require_descriptor_snapshot_identity(descriptor, identity)
            return b"".join(chunks)
        chunks.append(chunk)
        total += len(chunk)
        offset += len(chunk)
        if total > max_bytes:
            return None
    return None


def _image_part(content_type: str, data: bytes) -> JSONDict:
    return {
        "type": "image_url",
        "image_url": {
            "url": f"data:{content_type};base64,{encode_base64_ascii(data)}",
            "detail": "high",
        },
    }


def _prepared_parts(prepared: PreparedVisionImage) -> tuple[JSONDict, ...]:
    parts: list[JSONDict] = []
    for frame in prepared.frames:
        if prepared.total_frames > 1:
            timestamp = "unknown" if frame.timestamp_ms is None else str(frame.timestamp_ms)
            duration = "unknown" if frame.duration_ms is None else str(frame.duration_ms)
            parts.append(
                {
                    "type": "text",
                    "text": f"Animation frame {frame.index + 1}/{prepared.total_frames}; timestamp_ms={timestamp}; duration_ms={duration}.",
                }
            )
        parts.append(_image_part(frame.content_type, frame.data))
    primary = prepared.frames[0]
    note = f"Image preparation: source {prepared.source_geometry.width}x{prepared.source_geometry.height}; prepared {primary.geometry.width}x{primary.geometry.height}; initial encoding {primary.content_type}; transformations {', '.join(primary.transformations)}."
    if prepared.total_frames > 1:
        selected = ", ".join(str(frame.index) for frame in prepared.frames)
        note += f" Animation coverage: {prepared.outcome}; selected source indices [{selected}] of {prepared.total_frames} frames."
    if prepared.omitted_indices:
        note += f" Failed source frame indices: {list(prepared.omitted_indices)}."
    parts.append({"type": "text", "text": note})
    return tuple(parts)


def shape_descriptor_image_for_provider(
    *,
    descriptor: int,
    declared_content_type: str | None,
    config: ConfigProtocol,
    max_encoded_chars: int,
    formats: tuple[ImageEncodedFormat, ...] | None = None,
) -> ProviderImageProjection:
    try:
        source = _read_descriptor_limited(
            descriptor, max_bytes=provider_image_source_byte_limit(config)
        )
    except (OSError, SoAIError):
        return ProviderImageProjection((), "Image source could not be read.")
    if source is None:
        return ProviderImageProjection((), "Image source exceeded the size limit.")
    options = VisionPreparationOptions(
        maximum_source_bytes=provider_image_source_byte_limit(config),
        maximum_encoded_chars=max_encoded_chars,
        maximum_pixels=config.get_int(_MAX_PIXELS_KEY),
        jpeg_quality=config.get_int(_JPEG_QUALITY_KEY),
        formats=(formats if formats is not None else vision_encoding_formats("image/webp")),
    )
    prepared, failure = prepare_inline_image_for_prompt_relay(
        image_bytes=source,
        declared_content_type=declared_content_type,
        max_source_bytes=options.maximum_source_bytes,
        max_encoded_chars=options.maximum_encoded_chars,
        max_pixels=options.maximum_pixels,
        jpeg_quality=options.jpeg_quality,
        formats=options.formats,
    )
    if prepared is None:
        return ProviderImageProjection((), failure)
    return ProviderImageProjection(
        (_image_part(prepared.content_type, prepared.vision.frames[0].data),),
        None,
        build_prepared_vision_policies(prepared.vision, options),
    )


async def project_descriptor_image_for_provider(
    *,
    descriptor: int,
    config: ConfigProtocol,
    resources: VisionPreparationResources,
    animation_budget: VisionAnimationBudget,
    camera_origin: bool = False,
    request_context: RequestContext | None = None,
) -> ProviderImageProjection:
    deadline = deadline_after(30)
    try:
        source = await run_joined_thread_call(
            partial(
                _read_descriptor_limited,
                descriptor,
                max_bytes=provider_image_source_byte_limit(config),
            ),
            task_name="webui-provider-image-read",
            pool=resources.pool,
            admission_deadline=deadline,
            retain_resources_until_complete=True,
            preserve_cancellation_requests=True,
        )
        if source is None:
            return ProviderImageProjection((), "Image source exceeded the size limit.")
        preferred: ImageEncodedFormat = (
            "image/png"
            if camera_origin
            and not config.get_bool("SERVER.WEBUI.CHAT.CAMERA_VISION_IMAGE_OPTIMIZATION_ENABLED")
            else "image/webp"
        )
        options = animation_budget.constrain(
            VisionPreparationOptions(
                maximum_source_bytes=provider_image_source_byte_limit(config),
                maximum_encoded_chars=provider_image_encoded_char_limit(config),
                maximum_pixels=config.get_int(_MAX_PIXELS_KEY),
                jpeg_quality=config.get_int(_JPEG_QUALITY_KEY),
                formats=vision_encoding_formats(preferred),
            )
        )
        prepared = await prepare_vision_image_async(
            source,
            options,
            resources=resources,
            cancellation=CancellationToken("attachment-image"),
            deadline=deadline,
        )
        parts = await run_joined_thread_call(
            _prepared_parts,
            prepared,
            task_name="attachment-image-parts",
            pool=resources.pool,
            admission_deadline=deadline,
            retain_resources_until_complete=True,
            preserve_cancellation_requests=True,
        )
        animation_budget.accept(prepared)
        register_prepared_vision_policies(
            request_context.vision_image_policies if request_context is not None else None,
            prepared,
            options,
            encoded_allowances=(
                request_context.vision_encoded_allowances if request_context is not None else None
            ),
        )
        if request_context is not None:
            record_vision_encoded_allowance(
                request_context.vision_encoded_allowances, animation_budget.encoded_allowance
            )
        return ProviderImageProjection(parts, None)
    except TimeoutError:
        return ProviderImageProjection(
            (), "Image source could not be prepared before its read deadline."
        )
    except OSError:
        return ProviderImageProjection((), "Image source could not be read.")
    except SoAIError as exception:
        return ProviderImageProjection((), project_public_error(exception).message)
