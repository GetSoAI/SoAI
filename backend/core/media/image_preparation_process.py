"""SoAI - Retained large-image decode subprocess [backend/core/media/image_preparation_process.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import sys
from typing import TYPE_CHECKING, overload

from core.concurrency.cancellation import create_cancellation_watch_task
from core.concurrency.deadlines import MonotonicDeadline
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.concurrency.protocols import CancellationTokenProtocol
from core.concurrency.queue_race import race_queue_operation_against_signals
from core.concurrency.task_groups import cancel_and_await
from core.errors.exception_logging import log_handled_exception
from core.errors.exceptions import (
    PayloadTooLargeError,
    SoAITimeoutError,
    StateError,
    SystemMemoryExhaustedError,
    ValidationError,
)
from core.errors.public_projection import apply_public_error_payload
from core.files.content_errors import FileContentChangedError
from core.logging.trace import get_logger
from core.media.image_input_preparation import PreparedImageInput
from core.media.image_outcome_fields import decode_image_failure
from core.media.image_preparation_protocol import (
    IMAGE_PREPARATION_METADATA_BYTES,
    ImagePreparationRequest,
    decode_prepared_image,
    read_preparation_frame,
)
from core.media.image_request_errors import build_image_service_unavailable_error
from core.media.vision_image_contracts import PreparedVisionImage
from core.media.vision_preparation_request import VisionPreparationRequest
from core.media.vision_preparation_result import decode_prepared_vision
from core.meta.paths import get_backend_root
from core.security.public_text_redaction import (
    redact_public_text_fragments,
    sanitize_public_diagnostic_text,
)
from core.studio.admission_allowance import ImageAdmissionAllowance
from core.system.async_process_capture import BinaryCommandResult, run_argv_capture_bytes_async
from core.system.resource_limits import PROCESS_MEMORY_SUPERVISION_EXIT_CODE

if TYPE_CHECKING:
    from core.concurrency.bounded_blocking import BoundedBlockingPool

__all__ = ("prepare_image_in_child",)

LOGGER_NAME = "SoAI.core.media.image_preparation_process"
_OPERATION = "image_input.prepare_worker"


def _deadline_failure() -> SoAITimeoutError:
    failure = SoAITimeoutError("Image preparation exceeded its deadline. Submit the image again.")
    failure.public_message = failure.message
    failure.public_details = {"reason": "image_deadline_expired"}
    return failure


def _read_result(
    result: BinaryCommandResult, request: ImagePreparationRequest | VisionPreparationRequest
) -> PreparedImageInput | PreparedVisionImage:
    if result.timed_out:
        raise _deadline_failure()
    if result.return_code == PROCESS_MEMORY_SUPERVISION_EXIT_CODE:
        memory_failure = SystemMemoryExhaustedError(
            "There is insufficient system memory to prepare the image. Free memory and try again."
        )
        memory_failure.public_message = memory_failure.message
        raise memory_failure
    if result.return_code != 0:
        failure = build_image_service_unavailable_error(
            "The image preparation process stopped before completing. Try again.",
            reason="image_input_preparation_unavailable",
        )
        launch_diagnostic = sanitize_public_diagnostic_text(result.diagnostic)
        stderr_tail = redact_public_text_fragments(result.stderr.decode("utf-8", errors="replace"))
        summary = launch_diagnostic or sanitize_public_diagnostic_text(
            stderr_tail.rstrip().rpartition("\n")[2]
        )
        message = f"Image preparation worker exited unexpectedly with code {result.return_code}."
        if summary:
            message = f"{message} {summary}"
        log_handled_exception(
            get_logger(LOGGER_NAME),
            failure,
            message=message,
            operation=_OPERATION,
            level="error",
            details={
                "return_code": result.return_code,
                "launch_diagnostic": launch_diagnostic,
                "stderr_tail": stderr_tail,
            },
        )
        raise failure
    metadata, content = read_preparation_frame(result.stdout)
    status = metadata.get("status")
    if status == "prepared" and set(metadata) == {"status", "image"}:
        if isinstance(request, VisionPreparationRequest):
            return decode_prepared_vision(metadata["image"], content, request)
        return decode_prepared_image(metadata["image"], content, request)
    if not content:
        if status == "source_changed" and set(metadata) == {"status"}:
            raise FileContentChangedError("The staged image changed before preparation.")
        if status == "deadline" and set(metadata) == {"status"}:
            raise _deadline_failure()
        if status == "rejected" and set(metadata) == {"status", "failure"}:
            public = decode_image_failure(metadata["failure"])
            if public.code == PayloadTooLargeError.code:
                error: ValidationError | PayloadTooLargeError = PayloadTooLargeError(public.message)
            elif public.code == ValidationError.code:
                error = ValidationError(public.message)
            else:
                raise StateError("Image preparation returned an unknown failure code.")
            apply_public_error_payload(error, public)
            raise error
    raise StateError("Image preparation returned an invalid outcome.")


@overload
async def prepare_image_in_child(
    request: ImagePreparationRequest,
    descriptor: int,
    *,
    allowance: ImageAdmissionAllowance,
    pool: BoundedBlockingPool,
    cancellation: CancellationTokenProtocol,
    deadline: MonotonicDeadline,
) -> PreparedImageInput: ...


@overload
async def prepare_image_in_child(
    request: VisionPreparationRequest,
    descriptor: int,
    *,
    allowance: ImageAdmissionAllowance,
    pool: BoundedBlockingPool,
    cancellation: CancellationTokenProtocol,
    deadline: MonotonicDeadline,
) -> PreparedVisionImage: ...


async def prepare_image_in_child(
    request: ImagePreparationRequest | VisionPreparationRequest,
    descriptor: int,
    *,
    allowance: ImageAdmissionAllowance,
    pool: BoundedBlockingPool,
    cancellation: CancellationTokenProtocol,
    deadline: MonotonicDeadline,
) -> PreparedImageInput | PreparedVisionImage:
    async def run() -> PreparedImageInput | PreparedVisionImage:
        lease = await allowance.acquire(deadline)
        try:
            cancellation.raise_if_cancelled()
            remaining = deadline.remaining_seconds()
            if remaining <= 0:
                raise _deadline_failure()
            try:
                async with asyncio.timeout_at(deadline.deadline_monotonic):
                    result = await run_argv_capture_bytes_async(
                        (
                            sys.executable,
                            "-m",
                            "core.media.image_preparation_worker",
                            request.encode(),
                            str(remaining),
                        ),
                        stdin_descriptor=descriptor,
                        timeout=remaining,
                        cwd=get_backend_root(),
                        max_stdout_bytes=(
                            request.options.maximum_execution_bytes
                            if isinstance(request, VisionPreparationRequest)
                            else request.limits.maximum_execution_bytes
                        )
                        + IMAGE_PREPARATION_METADATA_BYTES,
                        stderr_tail_bytes=IMAGE_PREPARATION_METADATA_BYTES,
                        preparation_pool=pool,
                    )
            except TimeoutError as exception:
                raise _deadline_failure() from exception
            except PayloadTooLargeError as exception:
                raise StateError("Image preparation exceeded its response limit.") from exception
            cancellation.raise_if_cancelled()
            if deadline.expired():
                raise _deadline_failure()
            try:
                return await run_joined_thread_call(
                    _read_result,
                    result,
                    request,
                    task_name="image-preparation-response",
                    pool=pool,
                    admission_deadline=deadline,
                    retain_resources_until_complete=True,
                )
            except ValidationError as exception:
                if exception.public_message is not None:
                    raise
                raise StateError("Image preparation returned invalid metadata.") from exception
        finally:
            lease.release()

    cancelled = asyncio.Event()
    watcher = create_cancellation_watch_task(cancellation, cancelled)
    try:
        outcome = await race_queue_operation_against_signals(
            run(), (cancelled,), timeout_seconds=None
        )
        cancellation.raise_if_cancelled()
        if outcome.value is None:
            raise StateError("Image preparation ended without a result.")
        return outcome.value
    finally:
        await cancel_and_await((watcher,))
