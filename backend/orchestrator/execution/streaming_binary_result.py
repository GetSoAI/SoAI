"""SoAI - Binary orchestrator stream delivery and replay handling [backend/orchestrator/execution/streaming_binary_result.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import AsyncIterable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.concurrency.async_iterators import close_async_iterator_if_supported
from core.concurrency.deadlines import deadline_after, earliest_deadline
from core.errors.exception_coercion import coerce_to_soai_error
from core.errors.exception_logging import log_exception
from core.errors.exceptions import StateError
from core.errors.recoverable_exceptions import RECOVERABLE_EXCEPTIONS
from core.logging.protocols import TraceLogger
from core.logging.trace import get_logger
from core.openai.wav_metadata import resolve_wav_duration_seconds
from core.orchestrator.protocols_queue import OrchestratorQueueProtocol
from core.tasks.task import Task
from core.timing.constants import LONG_REQUEST_TIMEOUT_SEC
from orchestrator.execution.binary_dedup_replay import (
    BinaryReplayRecorder,
    iter_binary_replay_file,
)
from orchestrator.execution.internal_protocols import ActiveInferenceRegistryProtocol
from orchestrator.execution.result_processing_error import ResultProcessingError
from orchestrator.execution.speech_output_encoding import (
    encode_speech,
    require_current_speech_task,
)
from orchestrator.execution.stream_delivery import deliver_stream_chunk
from orchestrator.execution.stream_iteration import (
    StreamIterationRequest,
    build_stream_iterator,
)
from orchestrator.execution.streaming import ChunkDeliveryTimeoutError

if TYPE_CHECKING:
    from core.concurrency.deadlines import MonotonicDeadline
    from core.media.audio_conversion import AudioConversionResources
    from core.streaming.stream_chunk import StreamChunk
    from orchestrator.execution.speech_output_encoding import SpeechDelivery

__all__ = (
    "BinaryStreamingResult",
    "handle_streaming_binary",
)

LOGGER_NAME = "SoAI.orchestrator.execution.streaming_binary_result"
OPERATION_ORCHESTRATOR_HANDLE_STREAMING_RESULT_BINARY = (
    "orchestrator.handle_streaming_result.binary"
)
OPERATION_ORCHESTRATOR_HANDLE_STREAMING_RESULT_BINARY_FINALIZE = (
    "orchestrator.handle_streaming_result.binary.finalize"
)
_BINARY_STREAM_HEADER_LIMIT_BYTES = 4096


def _detect_binary_progress(chunk: bytes) -> bool:
    return bool(chunk)


@dataclass(frozen=True, slots=True)
class BinaryStreamingResult:
    replay_temp_path: str | None
    output_bytes: int
    output_duration_seconds: float | None
    replay_window_seconds: float | None = None


async def handle_streaming_binary(
    *,
    queue: OrchestratorQueueProtocol,
    active_inferences: ActiveInferenceRegistryProtocol,
    task: Task,
    result: AsyncIterable[StreamChunk],
    tracking_id: str,
    streaming_chunk_delivery_timeout: float,
    first_chunk_timeout: float,
    streaming_idle_timeout: float,
    temp_directory: str | None,
    dedup_hash: str | None,
    speech_delivery: SpeechDelivery | None = None,
    audio_resources: AudioConversionResources | None = None,
    speech_conversion_timeout: float = LONG_REQUEST_TIMEOUT_SEC,
) -> BinaryStreamingResult:
    logger = get_logger(LOGGER_NAME)
    replay_recorder = None
    native_duration = None
    encoded_replay_path = None
    chunks = None
    delivery_deadline = None
    output_bytes = 0
    header_sample = bytearray()
    stream_completed = False
    speech_encoding = speech_delivery.output_encoding if speech_delivery is not None else None
    pcm_sample_rate = speech_delivery.pcm_sample_rate if speech_delivery is not None else None
    try:
        stream_request = StreamIterationRequest(
            streaming_idle_timeout=streaming_idle_timeout,
            first_chunk_timeout=first_chunk_timeout,
            tracking_id=tracking_id,
            result=result,
            task=task,
            active_inferences=active_inferences,
            queue=queue,
            prepare_chunk=lambda chunk: (chunk, _detect_binary_progress(chunk)),
        )
        chunks = build_stream_iterator(stream_request)
        if speech_encoding is not None:
            budget = task.require_orchestration_context().execution_budget
            if budget is None:
                raise StateError("Speech encoding requires an admitted execution deadline.")
            if temp_directory is None:
                raise StateError("Speech encoding requires a configured temporary directory.")
            if audio_resources is None:
                raise StateError("Compressed speech encoding requires conversion resources.")
            replay_recorder = await BinaryReplayRecorder.create(temp_directory)
            native_duration = await encode_speech(
                chunks,
                task=task,
                queue=queue,
                active_inferences=active_inferences,
                tracking_id=tracking_id,
                encoding=speech_encoding,
                conversion_timeout=speech_conversion_timeout,
                destination=replay_recorder.output,
                resources=audio_resources,
                temp_directory=temp_directory,
            )
            delivery_deadline = earliest_deadline(
                budget.caller_deadline, deadline_after(streaming_idle_timeout)
            )
            encoded_replay_path = await _finalize_binary_replay(
                replay_recorder=replay_recorder,
                streaming_chunk_delivery_timeout=streaming_chunk_delivery_timeout,
                delivery_deadline=delivery_deadline,
                logger=logger,
            )
            chunks = iter_binary_replay_file(encoded_replay_path)
        else:
            replay_recorder = await _create_binary_replay_recorder(
                dedup_hash=dedup_hash,
                temp_directory=temp_directory,
                logger=logger,
            )
        async for chunk_bytes in chunks:
            output_bytes += len(chunk_bytes)
            if native_duration is None and len(header_sample) < _BINARY_STREAM_HEADER_LIMIT_BYTES:
                remaining = _BINARY_STREAM_HEADER_LIMIT_BYTES - len(header_sample)
                header_sample.extend(chunk_bytes[:remaining])
            await deliver_stream_chunk(
                task=task,
                chunk_bytes=chunk_bytes,
                streaming_chunk_delivery_timeout=_delivery_timeout(
                    streaming_chunk_delivery_timeout, delivery_deadline
                ),
                operation=OPERATION_ORCHESTRATOR_HANDLE_STREAMING_RESULT_BINARY,
                logger=logger,
                attempt_queue=queue if encoded_replay_path is not None else None,
            )
            if replay_recorder is not None and encoded_replay_path is None:
                await replay_recorder.write_chunk(
                    chunk_bytes,
                    timeout_sec=_delivery_timeout(
                        streaming_chunk_delivery_timeout, delivery_deadline
                    ),
                )
        _delivery_timeout(streaming_chunk_delivery_timeout, delivery_deadline)
        if encoded_replay_path is not None:
            await require_current_speech_task(queue, task)
        stream_completed = True
    except ChunkDeliveryTimeoutError:
        raise
    except TimeoutError as exception:
        _delivery_timeout(streaming_chunk_delivery_timeout, delivery_deadline)
        raise _coerce_binary_replay_io_error(
            exception,
            logger=logger,
            operation=OPERATION_ORCHESTRATOR_HANDLE_STREAMING_RESULT_BINARY,
            message="Streaming binary replay handling timed out.",
        ) from exception
    except OSError as exception:
        raise _coerce_binary_replay_io_error(
            exception,
            logger=logger,
            operation=OPERATION_ORCHESTRATOR_HANDLE_STREAMING_RESULT_BINARY,
            message="Streaming binary replay handling failed.",
        ) from exception
    except RECOVERABLE_EXCEPTIONS as exception:
        coerced_exception = coerce_to_soai_error(
            exception,
            operation=OPERATION_ORCHESTRATOR_HANDLE_STREAMING_RESULT_BINARY,
        )
        log_exception(
            logger,
            coerced_exception,
            message="Streaming binary replay handling failed.",
            operation=OPERATION_ORCHESTRATOR_HANDLE_STREAMING_RESULT_BINARY,
        )
        raise coerced_exception from exception
    finally:
        try:
            if chunks is not None:
                await close_async_iterator_if_supported(chunks)
        finally:
            if not stream_completed or (encoded_replay_path is not None and not dedup_hash):
                await _discard_binary_replay_recorder(replay_recorder, logger)
    duration = (
        native_duration
        if native_duration is not None
        else resolve_wav_duration_seconds(header_sample)
    )
    if pcm_sample_rate is not None:
        duration = output_bytes / (2 * pcm_sample_rate)
    if replay_recorder is None or encoded_replay_path is not None:
        return BinaryStreamingResult(
            replay_temp_path=encoded_replay_path if dedup_hash else None,
            output_bytes=output_bytes,
            output_duration_seconds=duration,
            replay_window_seconds=(
                streaming_idle_timeout if dedup_hash and encoded_replay_path else None
            ),
        )
    replay_temp_path = await _finalize_binary_replay(
        replay_recorder=replay_recorder,
        streaming_chunk_delivery_timeout=streaming_chunk_delivery_timeout,
        delivery_deadline=delivery_deadline,
        logger=logger,
    )
    return BinaryStreamingResult(
        replay_temp_path=replay_temp_path,
        output_bytes=output_bytes,
        output_duration_seconds=duration,
    )


def _delivery_timeout(timeout_seconds: float, deadline: MonotonicDeadline | None) -> float:
    if deadline is None:
        return timeout_seconds
    remaining = deadline.remaining_seconds()
    if remaining <= 0:
        raise ChunkDeliveryTimeoutError(0)
    return min(timeout_seconds, remaining)


async def _create_binary_replay_recorder(
    *,
    dedup_hash: str | None,
    temp_directory: str | None,
    logger: TraceLogger,
) -> BinaryReplayRecorder | None:
    if not dedup_hash:
        return None
    if temp_directory is None:
        raise StateError("Missing temp directory for deduplicated binary replay.")
    try:
        return await BinaryReplayRecorder.create(temp_directory)
    except OSError as exception:
        raise _coerce_binary_replay_io_error(
            exception,
            logger=logger,
            operation=OPERATION_ORCHESTRATOR_HANDLE_STREAMING_RESULT_BINARY,
            message="Streaming binary replay creation failed.",
        ) from exception


async def _finalize_binary_replay(
    *,
    replay_recorder: BinaryReplayRecorder,
    streaming_chunk_delivery_timeout: float,
    delivery_deadline: MonotonicDeadline | None,
    logger: TraceLogger,
) -> str:
    finalized = False
    try:
        replay_temp_path = await replay_recorder.finalize(
            timeout_sec=_delivery_timeout(streaming_chunk_delivery_timeout, delivery_deadline),
        )
        _delivery_timeout(streaming_chunk_delivery_timeout, delivery_deadline)
        finalized = True
        return replay_temp_path
    except TimeoutError as exception:
        _delivery_timeout(streaming_chunk_delivery_timeout, delivery_deadline)
        raise _coerce_binary_replay_io_error(
            exception,
            logger=logger,
            operation=OPERATION_ORCHESTRATOR_HANDLE_STREAMING_RESULT_BINARY_FINALIZE,
            message="Streaming binary replay finalization timed out.",
        ) from exception
    except OSError as exception:
        raise _coerce_binary_replay_io_error(
            exception,
            logger=logger,
            operation=OPERATION_ORCHESTRATOR_HANDLE_STREAMING_RESULT_BINARY_FINALIZE,
            message="Streaming binary replay finalization failed.",
        ) from exception
    finally:
        if not finalized:
            await _discard_binary_replay_recorder(replay_recorder, logger)


async def _discard_binary_replay_recorder(
    replay_recorder: BinaryReplayRecorder | None,
    logger: TraceLogger,
) -> None:
    if replay_recorder is None:
        return
    try:
        await replay_recorder.discard()
    except OSError as exception:
        log_exception(
            logger,
            exception,
            message="Failed to discard binary replay temp file.",
            operation=OPERATION_ORCHESTRATOR_HANDLE_STREAMING_RESULT_BINARY,
            level="warning",
        )


def _coerce_binary_replay_io_error(
    exception: OSError | TimeoutError,
    *,
    logger: TraceLogger,
    operation: str,
    message: str,
) -> ResultProcessingError:
    result_exception = ResultProcessingError(
        "Internal binary streaming replay IO failed.",
        operation=operation,
        details={"error": str(exception)},
        cause=exception,
    )
    log_exception(
        logger,
        result_exception,
        message=message,
        operation=operation,
    )
    return result_exception
