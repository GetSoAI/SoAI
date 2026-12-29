"""SoAI - Owned tool image preparation and verified reuse [backend/features/agent/runtime/tool_image_preparation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import hashlib
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from core.concurrency.cancellation import CancellationToken
from core.concurrency.deadlines import deadline_after
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exceptions import PayloadTooLargeError, ValidationError
from core.files.inline_image_preparation import DEFAULT_PROMPT_RELAY_IMAGE_MAX_SOURCE_BYTES
from core.media.vision_image_contracts import VisionPreparationOptions
from core.media.vision_preparation_async import prepare_vision_image_async
from core.serialization.base64_values import decode_base64_ascii

if TYPE_CHECKING:
    from core.concurrency.deadlines import MonotonicDeadline
    from core.media.vision_animation_budget import VisionAnimationBudget
    from core.media.vision_image_contracts import PreparedVisionImage
    from core.media.vision_image_policy import VisionImagePolicy
    from core.media.vision_preparation_async import VisionPreparationResources
    from core.runtime.request_context import RequestContext
    from features.agent.runtime.tool_image_payloads import ToolImagePayload

__all__ = ("PreparedToolImage", "prepare_tool_image")


@dataclass(frozen=True, slots=True)
class PreparedToolImage:
    vision: PreparedVisionImage
    options: VisionPreparationOptions
    reused: bool


def _decode_source(encoded: str) -> tuple[bytes, str]:
    if len(encoded) > 4 * ((DEFAULT_PROMPT_RELAY_IMAGE_MAX_SOURCE_BYTES + 2) // 3):
        raise PayloadTooLargeError("The tool image exceeds its source byte allowance.")
    data = decode_base64_ascii(
        encoded, error_message="The tool image contains invalid base64 data."
    )
    if len(data) > DEFAULT_PROMPT_RELAY_IMAGE_MAX_SOURCE_BYTES:
        raise PayloadTooLargeError("The tool image exceeds its source byte allowance.")
    return data, hashlib.sha256(data).hexdigest()


async def prepare_tool_image(
    payload: ToolImagePayload,
    *,
    resources: VisionPreparationResources,
    context: RequestContext,
    maximum_encoded_chars: int,
    maximum_pixels: int,
    animation_budget: VisionAnimationBudget,
    deadline: MonotonicDeadline | None = None,
) -> PreparedToolImage:
    deadline = deadline if deadline is not None else deadline_after(30)
    source, digest = await run_joined_thread_call(
        _decode_source,
        payload.image_base64,
        task_name="tool-image-source",
        pool=resources.pool,
        admission_deadline=deadline,
        retain_resources_until_complete=True,
        preserve_cancellation_requests=True,
    )
    matching = tuple(
        policy
        for policy in context.vision_image_policies
        if policy.prepared_sha256 == digest
        and payload.declared_content_type in (None, policy.content_type)
    )
    options = VisionPreparationOptions(
        maximum_source_bytes=DEFAULT_PROMPT_RELAY_IMAGE_MAX_SOURCE_BYTES,
        maximum_encoded_chars=maximum_encoded_chars,
        maximum_pixels=maximum_pixels,
    )
    prepared_policy: VisionImagePolicy | None = None
    if matching:
        policy = matching[0]
        if policy.width * policy.height <= maximum_pixels:
            prepared_policy = policy
        qualities = {policy.jpeg_quality for policy in matching}
        if len(qualities) == 1:
            options = replace(options, jpeg_quality=policy.jpeg_quality)
        formats = tuple(
            encoding
            for encoding in policy.formats
            if all(encoding in accepted.formats for accepted in matching)
        )
        if prepared_policy is None and len(qualities) > 1:
            formats = tuple(encoding for encoding in formats if encoding != "image/jpeg")
        if not formats:
            raise ValidationError("The tool image has conflicting accepted encoding controls.")
        options = replace(options, formats=formats)
    if prepared_policy is None and payload.tool_name == "read_video":
        formats = tuple(encoding for encoding in options.formats if encoding != "image/jpeg")
        if not formats:
            raise ValidationError("Existing video frames require lossless relay encoding.")
        options = replace(options, formats=formats)
    options = animation_budget.constrain(options)
    prepared = await prepare_vision_image_async(
        source,
        options,
        resources=resources,
        cancellation=CancellationToken(context.cancellation_id, owner="tool-image-preparation"),
        deadline=deadline,
        prepared_policy=prepared_policy,
    )
    return PreparedToolImage(prepared, options, prepared_policy is not None)
