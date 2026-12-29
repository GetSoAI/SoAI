"""SoAI - Owned process for large image decoding [backend/core/media/image_preparation_worker.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
import sys

from PIL import Image

from core.concurrency.cancellation import CancellationToken
from core.concurrency.deadlines import deadline_after
from core.config.byte_sizes import GIB_BYTES
from core.errors.exceptions import PayloadTooLargeError, ValidationError
from core.errors.public_projection import project_specific_public_error
from core.files.content_errors import FileContentChangedError
from core.files.content_verification import read_verified_descriptor_bytes
from core.media.image_input_preparation import prepare_image_input
from core.media.image_outcome_fields import encode_image_failure
from core.media.image_preparation_protocol import (
    IMAGE_PREPARATION_METADATA_BYTES,
    ImagePreparationRequest,
    encode_prepared_image,
)
from core.media.image_request_errors import (
    build_image_input_limit_error,
    build_image_request_validation_error,
)
from core.media.image_source_constraints import MAXIMUM_FITTED_SOURCE_PIXELS
from core.media.vision_image_preparation import (
    prepare_vision_image,
    verify_prepared_vision_source,
)
from core.media.vision_preparation_request import VisionPreparationRequest
from core.media.vision_preparation_result import encode_prepared_vision
from core.serialization.json import serialize_json_compact_stable
from core.serialization.json_parsing import parse_json_dict
from core.system.process_memory_headroom import available_process_memory_bytes
from core.system.resource_limits import (
    PROCESS_MEMORY_SUPERVISION_EXIT_CODE,
    limit_current_process_memory,
)
from core.types.json import JSONDict

__all__ = ("main",)


def _send(metadata: JSONDict, content: bytes = b"") -> None:
    header = serialize_json_compact_stable(metadata).encode("utf-8") + b"\n"
    if len(header) > IMAGE_PREPARATION_METADATA_BYTES:
        raise ValidationError("Image preparation metadata exceeds its private limit.")
    sys.stdout.buffer.write(header)
    sys.stdout.buffer.write(content)
    sys.stdout.buffer.flush()


def main() -> None:
    raw = sys.argv[1]
    request = (
        VisionPreparationRequest.decode(raw)
        if parse_json_dict(raw, reject_duplicate_keys=True).get("role") == "vision"
        else ImagePreparationRequest.decode(raw)
    )
    deadline = deadline_after(float(sys.argv[2]))
    cancellation = CancellationToken("image-preparation-worker")
    try:
        memory_limit = min(6 * GIB_BYTES, available_process_memory_bytes() // 2)
        if memory_limit <= 0:
            raise MemoryError
        limit_current_process_memory(
            memory_limit, exceeded_exit_code=PROCESS_MEMORY_SUPERVISION_EXIT_CODE
        )
        Image.MAX_IMAGE_PIXELS = (
            request.maximum_source_pixels
            if isinstance(request, VisionPreparationRequest)
            else MAXIMUM_FITTED_SOURCE_PIXELS
        )
        try:
            source = read_verified_descriptor_bytes(
                sys.stdin.fileno(),
                expected_size=request.source_size,
                expected_sha256=request.source_sha256,
                maximum_bytes=(
                    request.options.maximum_source_bytes
                    if isinstance(request, VisionPreparationRequest)
                    else request.limits.maximum_source_bytes
                ),
                cancellation=cancellation,
                deadline=deadline,
            )
            if isinstance(request, VisionPreparationRequest):
                vision = (
                    verify_prepared_vision_source(source, request.prepared_policy, request.options)
                    if request.prepared_policy is not None
                    else prepare_vision_image(
                        source, request.options, cancellation=cancellation, deadline=deadline
                    )
                )
                metadata, content = encode_prepared_vision(vision)
            else:
                prepared = prepare_image_input(
                    source,
                    role=request.role,
                    limits=request.limits,
                    cancellation=cancellation,
                    deadline=deadline,
                    mask_target=request.mask_target,
                    allowed_content_types=request.allowed_content_types,
                )
                metadata, content = encode_prepared_image(prepared)
        except FileContentChangedError:
            _send({"status": "source_changed"})
        except (ValidationError, PayloadTooLargeError) as exception:
            failure = project_specific_public_error(exception)
            if failure is None and isinstance(request, VisionPreparationRequest):
                public = (
                    build_image_input_limit_error(
                        "The image exceeds a configured preparation resource limit. Select a smaller image or fewer frames.",
                        param="image",
                        details={"limit_type": "vision_preparation"},
                    )
                    if isinstance(exception, PayloadTooLargeError)
                    else build_image_request_validation_error(
                        "The image is corrupt or unsupported, or its inspection parameters are invalid. Select a readable image and valid crop or resize.",
                        param="image",
                    )
                )
                failure = project_specific_public_error(public)
            if failure is None:
                raise
            _send({"status": "rejected", "failure": encode_image_failure(failure)})
        except TimeoutError:
            _send({"status": "deadline"})
        else:
            _send({"status": "prepared", "image": metadata}, content)
    except MemoryError:
        os._exit(PROCESS_MEMORY_SUPERVISION_EXIT_CODE)


if __name__ == "__main__":
    main()
