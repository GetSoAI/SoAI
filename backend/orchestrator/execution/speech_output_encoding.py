"""SoAI - Native speech output encoding [backend/orchestrator/execution/speech_output_encoding.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import os
import wave
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING

from core.concurrency.async_iterators import close_async_iterator_if_supported
from core.concurrency.deadlines import deadline_after, earliest_deadline
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exceptions import (
    InsufficientDiskSpaceError,
    ModelOutputContractError,
    PayloadTooLargeError,
    ProcessError,
    ServiceUnavailableError,
    SoAITimeoutError,
    StateError,
)
from core.errors.payload import ErrorPublicPayload
from core.errors.public_projection import apply_public_error_payload, project_public_error
from core.files.staged_transfer import STAGED_TRANSFER_CHUNK_SIZE
from core.files.temp_directory_scope import scoped_temp_directory
from core.filesystem.operation_errors import build_filesystem_operation_error
from core.hardware.reservation_claims import scoped_disk_reservation
from core.hardware.reserved_writes import write_reserved_bytes
from core.media.audio_conversion import convert_audio
from core.media.audio_encoding import AudioEncoding
from core.media.built_in_speech_catalog import BUILT_IN_SPEECH_RUNTIME
from core.media.built_in_speech_request import SPEECH_SAMPLE_RATE
from core.media.job_storage import scoped_media_output
from core.media.media_source import scoped_media_source
from core.media.process_runtime import resolve_managed_media_executable
from core.openai.tts_media_types import MAXIMUM_NATIVE_SPEECH_BYTES
from core.plugins.builtin_names import bundled_plugin_speech_conversion_formats
from core.streaming.bounded_stream import bounded_byte_stream
from core.tasks.orchestration_authority import is_current_routing_binding
from core.tasks.type_catalog import TASK_TYPE_TEXT_TO_SPEECH
from orchestrator.execution.result_processing_error import ResultProcessingError

if TYPE_CHECKING:
    from collections.abc import AsyncIterable

    from core.media.audio_conversion import AudioConversionResources
    from core.media.audio_encoding import AudioDestination
    from core.orchestrator.protocols_queue import OrchestratorQueueProtocol
    from core.streaming.stream_chunk import StreamChunk
    from core.tasks.task import Task
    from orchestrator.execution.internal_protocols import ActiveInferenceRegistryProtocol

__all__ = (
    "encode_speech",
    "require_current_speech_task",
    "require_speech_encoder",
    "resolve_speech_delivery",
)


@dataclass(frozen=True, slots=True)
class SpeechDelivery:
    output_encoding: AudioEncoding | None = None
    pcm_sample_rate: int | None = None


async def require_speech_encoder() -> None:
    try:
        await resolve_managed_media_executable("ffmpeg")
    except ServiceUnavailableError as error:
        failure = ResultProcessingError("Speech output conversion is unavailable.", cause=error)
        apply_public_error_payload(failure, project_public_error(error))
        raise failure from error


def resolve_speech_delivery(task: Task, plugin_name: str) -> SpeechDelivery | None:
    if task.task_type != TASK_TYPE_TEXT_TO_SPEECH:
        return None
    built_in = plugin_name == BUILT_IN_SPEECH_RUNTIME
    convertible = (
        ("mp3", "flac", "opus", "aac")
        if built_in
        else bundled_plugin_speech_conversion_formats(plugin_name)
    )
    if not convertible:
        return None
    context = task.require_orchestration_context()
    if context.event is None:
        raise StateError("Speech output delivery requires an inference event.")
    response_format = context.event.payload.get("response_format")
    if isinstance(response_format, str) and response_format in convertible:
        match response_format:
            case "mp3" | "flac" | "aac":
                return SpeechDelivery(output_encoding=AudioEncoding(response_format, channels=1))
            case "opus":
                return SpeechDelivery(output_encoding=AudioEncoding("ogg", channels=1))
            case _:
                raise StateError("Unsupported speech conversion declaration.")
    if built_in:
        return SpeechDelivery(
            pcm_sample_rate=SPEECH_SAMPLE_RATE if response_format == "pcm" else None
        )
    return None


async def require_current_speech_task(queue: OrchestratorQueueProtocol, task: Task) -> None:
    current = await queue.task_registry.get(task.task_id)
    if (
        current is None
        or current.status.is_terminal()
        or not is_current_routing_binding(task, current)
        or await queue.is_task_cancelled(current)
    ):
        raise asyncio.CancelledError()


def _require_native_wav(path: str) -> float:
    try:
        with wave.open(path, "rb") as source:
            frames = source.getnframes()
            if frames > 0 and source.getnchannels() == 1 and source.getsampwidth() == 2:
                source.setpos(frames - 1)
                if len(source.readframes(1)) == 2:
                    return frames / source.getframerate()
    except (EOFError, wave.Error) as exception:
        raise ModelOutputContractError(
            "The speech runtime returned invalid WAV audio."
        ) from exception
    raise ModelOutputContractError("The speech runtime returned incomplete WAV audio.")


async def encode_speech(
    source: AsyncIterable[StreamChunk],
    *,
    task: Task,
    queue: OrchestratorQueueProtocol,
    active_inferences: ActiveInferenceRegistryProtocol,
    tracking_id: str,
    encoding: AudioEncoding,
    conversion_timeout: float,
    destination: AudioDestination,
    temp_directory: str | None,
    resources: AudioConversionResources,
) -> float:
    budget = task.require_orchestration_context().execution_budget
    if budget is None:
        raise StateError("Speech encoding requires an admitted execution budget.")
    caller_deadline = budget.caller_deadline
    maximum_bytes = MAXIMUM_NATIVE_SPEECH_BYTES
    try:
        async with (
            scoped_temp_directory(
                directory=temp_directory,
                prefix="tmpaudio_input_",
                operation_label="speech-audio",
                pool=resources.pool,
                deadline=caller_deadline,
            ) as scratch,
            scoped_disk_reservation(
                resources.storage,
                path=scratch,
                required_bytes=2 * maximum_bytes,
                operation="speech-audio",
                pool=resources.pool,
                deadline=caller_deadline,
            ) as reservation,
        ):
            input_path = os.path.join(scratch, "native.wav")
            reader = bounded_byte_stream(
                source, maximum_bytes=maximum_bytes, batch_bytes=STAGED_TRANSFER_CHUNK_SIZE
            )
            try:
                async with asyncio.timeout_at(
                    caller_deadline.deadline_monotonic if caller_deadline is not None else None
                ):
                    async with scoped_media_output(
                        input_path, pool=resources.pool, deadline=caller_deadline
                    ) as target:
                        async for chunk in reader:
                            await run_joined_thread_call(
                                partial(
                                    write_reserved_bytes,
                                    target,
                                    chunk,
                                    reservation=reservation,
                                ),
                                task_name="speech-native-wav-write",
                                pool=resources.pool,
                                admission_deadline=caller_deadline,
                                retain_resources_until_complete=True,
                                preserve_cancellation_requests=True,
                            )
            except TimeoutError as exception:
                timeout_error = SoAITimeoutError(
                    "The speech request timed out while receiving audio."
                )
                timeout_error.public_message = timeout_error.message
                raise timeout_error from exception
            finally:
                await close_async_iterator_if_supported(reader)
            await active_inferences.mark_plugin_response_complete(tracking_id)
            await require_current_speech_task(queue, task)
            conversion_deadline = deadline_after(conversion_timeout)
            deadline = (
                earliest_deadline(caller_deadline, conversion_deadline) or conversion_deadline
            )
            duration = await run_joined_thread_call(
                _require_native_wav,
                input_path,
                task_name="speech-native-wav-validation",
                pool=resources.pool,
                admission_deadline=deadline,
                retain_resources_until_complete=True,
                preserve_cancellation_requests=True,
            )
            async with (
                asyncio.timeout_at(deadline.deadline_monotonic),
                resources.capacity,
            ):
                await require_current_speech_task(queue, task)
                async with scoped_media_source(
                    input_path, pool=resources.pool, deadline=deadline
                ) as native_wav:
                    await convert_audio(
                        await native_wav.prepare_input(deadline),
                        input_format="wav",
                        output=encoding,
                        maximum_input_bytes=maximum_bytes,
                        maximum_output_bytes=maximum_bytes,
                        deadline=deadline,
                        destination=destination,
                        output_reservation=reservation,
                        pool=resources.pool,
                    )
                    await native_wav.verify(deadline)
    except TimeoutError as exception:
        failure = ResultProcessingError("Speech output conversion timed out.", cause=exception)
        apply_public_error_payload(
            failure,
            ErrorPublicPayload(
                code=SoAITimeoutError.code, message=failure.message, http_status=504
            ),
        )
        raise failure from exception
    except OSError as exception:
        raise build_filesystem_operation_error(exception) from exception
    except (
        InsufficientDiskSpaceError,
        PayloadTooLargeError,
        ProcessError,
        ServiceUnavailableError,
        SoAITimeoutError,
    ) as exception:
        failure = ResultProcessingError("Speech output conversion failed.", cause=exception)
        public_error = project_public_error(exception)
        if isinstance(exception, SoAITimeoutError):
            public_error = ErrorPublicPayload(
                code=exception.code, message="Speech output conversion timed out.", http_status=504
            )
        elif isinstance(exception, PayloadTooLargeError):
            public_error = ErrorPublicPayload(
                code=exception.code,
                message="Speech audio exceeded its byte limit. Try a shorter request.",
                http_status=413,
            )
        apply_public_error_payload(failure, public_error)
        raise failure from exception
    await require_current_speech_task(queue, task)
    return duration
