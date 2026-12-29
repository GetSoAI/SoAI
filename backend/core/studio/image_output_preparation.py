"""SoAI - Studio output processing before durable staging [backend/core/studio/image_output_preparation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.concurrency.cancellation import check_cancellation_deadline
from core.errors.exceptions import PayloadTooLargeError, ValidationError
from core.errors.payload import ErrorPublicPayload
from core.errors.public_projection import apply_public_error_payload, project_public_error
from core.media.image_container_chunks import InvalidPngColorMetadataError
from core.media.image_encoding import ImageConversionFormatError
from core.media.image_gaussian_noise import ImageNoiseFormatError
from core.media.image_outcome_fields import decode_image_failure, encode_image_failure
from core.media.image_output_delivery import deliver_image_output, image_delivery_byte_limit
from core.media.image_request_delivery import read_image_delivery_framing, resolve_image_delivery
from core.media.image_runtime_result import ImageFailedOutput
from core.media.image_software_exif import stamp_image_software
from core.studio.follow_up_upscale import requested_follow_up_upscale
from core.studio.image_operations import studio_noise_percent

if TYPE_CHECKING:
    from core.concurrency.deadlines import MonotonicDeadline
    from core.concurrency.protocols import CancellationTokenProtocol
    from core.media.image_contracts import ImageOutputConstraint
    from core.media.image_runtime_result import ImageProducedOutput
    from core.studio.delivery_encoding import StudioDeliveryEncoding
    from core.studio.image_recipe import ImageRecipeRecord

__all__ = ("prepare_studio_output", "studio_output_conversion")


def studio_output_conversion(
    recipe: ImageRecipeRecord, output: ImageProducedOutput
) -> StudioDeliveryEncoding | None:
    if requested_follow_up_upscale(recipe.requested) is not None:
        return None
    encoding = recipe.delivery_encoding
    if encoding is None or encoding.content_type is None:
        return None
    if encoding.content_type == output.content_type and encoding.quality is None:
        return None
    return encoding


def prepare_studio_output(
    output: ImageProducedOutput,
    recipe: ImageRecipeRecord,
    outputs: ImageOutputConstraint,
    spent_bytes: int,
    source_box: tuple[int, int, int, int] | None,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
) -> ImageProducedOutput | ImageFailedOutput:
    requested = recipe.requested
    intermediate = requested_follow_up_upscale(requested) is not None
    noise_percent = 0 if intermediate else studio_noise_percent(requested) or 0
    encoding = studio_output_conversion(recipe, output)
    delivery_format = encoding.content_type if encoding is not None else None
    delivery_quality = encoding.quality if encoding is not None else None
    delivery = resolve_image_delivery(requested, output.geometry)
    maximum_bytes = image_delivery_byte_limit(
        output.geometry,
        delivery,
        outputs,
        recipe.resources.maximum_bytes,
        spent_bytes,
        source_box=source_box,
    )
    try:
        output = deliver_image_output(
            output,
            delivery,
            maximum_bytes=maximum_bytes,
            cancellation=cancellation,
            deadline=deadline,
            framing=read_image_delivery_framing(recipe.effective_request),
            source_box=source_box,
            noise_percent=noise_percent,
            delivery_format=delivery_format,
            delivery_quality=delivery_quality,
        )
        output = stamp_image_software(output, maximum_bytes)
        check_cancellation_deadline(
            cancellation.thread_event, deadline, operation="studio.image_output"
        )
        return output
    except (PayloadTooLargeError, ValidationError) as failure:
        noise_failure = isinstance(failure, ImageNoiseFormatError) or (
            noise_percent > 0 and encoding is None and isinstance(failure, PayloadTooLargeError)
        )
        if not (
            isinstance(failure, ImageConversionFormatError | InvalidPngColorMetadataError)
            or noise_failure
            or (encoding is not None and isinstance(failure, PayloadTooLargeError))
        ):
            raise
        message = (
            "This image format cannot preserve its sample precision with noise. Set Add noise to 0%."
            if isinstance(failure, ImageNoiseFormatError)
            else (
                "The image exceeds the delivery size limit. Choose a smaller output."
                if isinstance(failure, PayloadTooLargeError)
                else "The image could not be saved in the selected format."
            )
        )
        apply_public_error_payload(
            failure,
            ErrorPublicPayload(
                code=failure.code,
                message=message,
                param="noise_percent" if noise_failure else "delivery_format",
                details={"reason": "image_output_isolated"},
            ),
        )
        public = project_public_error(failure)
        return ImageFailedOutput(output.index, decode_image_failure(encode_image_failure(public)))
