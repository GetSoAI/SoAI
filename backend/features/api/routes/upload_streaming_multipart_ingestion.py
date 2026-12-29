"""SoAI - Streaming multipart request-body ingestion to parser thread [backend/features/api/routes/upload_streaming_multipart_ingestion.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from contextlib import aclosing
from typing import TYPE_CHECKING

from starlette.requests import ClientDisconnect

from core.concurrency.cancellation import TaskCancelledError, create_cancellation_watch_task
from core.concurrency.cancellation_cleanup import cancellation_cleanup
from core.concurrency.ephemeral_tasks import create_ephemeral_task
from core.concurrency.queue_race import QueueRaceOutcome, race_queue_operation_against_signals
from core.concurrency.task_groups import cancel_and_await
from core.errors.exceptions import StateError, ValidationError
from core.logging.protocols import TraceLogger
from features.api.routes.internal_protocols import (
    MultipartBytesReporter,
    MultipartFieldReporter,
    MultipartFileStartReporter,
)
from features.api.routes.upload_streaming_multipart_primitives import (
    drain_and_signal_queue,
)
from features.api.routes.upload_streaming_multipart_processing import (
    drain_progress_callbacks,
)
from features.api.routes.upload_streaming_multipart_queueing import enqueue_parser_chunk
from features.api.routes.upload_streaming_multipart_worker_state import (
    StreamingMultipartWorkerState,
)

if TYPE_CHECKING:
    from fastapi import Request

    from core.concurrency.protocols import CancellationTokenProtocol

__all__ = (
    "drain_progress",
    "enqueue_chunk_or_fail",
    "finalize_parser_input",
    "ingest_request_stream",
    "note_stream_bytes_done",
)


def drain_progress(
    *,
    state: StreamingMultipartWorkerState,
    report_bytes: MultipartBytesReporter,
    report_field: MultipartFieldReporter | None,
    report_file_start: MultipartFileStartReporter | None,
    token: CancellationTokenProtocol,
    logger: TraceLogger,
) -> Exception | None:
    return drain_progress_callbacks(
        progress_queue=state.progress_queue,
        report_bytes=report_bytes,
        report_field=report_field,
        report_file_start=report_file_start,
        token=token,
        logger=logger,
        chunk_queue=state.chunk_queue,
    )


def note_stream_bytes_done(
    *,
    stream_bytes_done: int,
    chunk: bytes,
    report_stream_bytes: MultipartBytesReporter | None,
) -> int:
    next_stream_bytes_done = stream_bytes_done + len(chunk)
    if report_stream_bytes is not None:
        report_stream_bytes(next_stream_bytes_done)
    return next_stream_bytes_done


async def enqueue_chunk_or_fail(
    *,
    state: StreamingMultipartWorkerState,
    item: bytes | None,
    token: CancellationTokenProtocol,
    stall_message: str,
) -> None:
    was_enqueued = await enqueue_parser_chunk(
        state,
        item=item,
        token=token,
    )
    if was_enqueued:
        return
    token.cancel(stall_message)
    drain_and_signal_queue(state.chunk_queue)
    raise ValidationError("Invalid multipart payload.")


async def ingest_request_stream(
    request: Request,
    *,
    state: StreamingMultipartWorkerState,
    token: CancellationTokenProtocol,
    report_bytes: MultipartBytesReporter,
    report_field: MultipartFieldReporter | None,
    report_file_start: MultipartFileStartReporter | None,
    report_stream_bytes: MultipartBytesReporter | None,
    logger: TraceLogger,
    interrupt_body_on_cancellation: bool = False,
) -> Exception | None:
    async def read_body() -> Exception | None:
        stream_bytes_done = 0
        async with aclosing(request.stream()) as body:
            async for chunk in body:
                token.raise_if_cancelled()
                callback_error = drain_progress(
                    state=state,
                    report_bytes=report_bytes,
                    report_field=report_field,
                    report_file_start=report_file_start,
                    token=token,
                    logger=logger,
                )
                if callback_error is not None:
                    return callback_error
                if not chunk:
                    continue
                stream_bytes_done = note_stream_bytes_done(
                    stream_bytes_done=stream_bytes_done,
                    chunk=chunk,
                    report_stream_bytes=report_stream_bytes,
                )
                await enqueue_chunk_or_fail(
                    state=state,
                    item=chunk,
                    token=token,
                    stall_message="Multipart parser stalled while reading request body.",
                )
                callback_error = drain_progress(
                    state=state,
                    report_bytes=report_bytes,
                    report_field=report_field,
                    report_file_start=report_file_start,
                    token=token,
                    logger=logger,
                )
                if state.has_failed() or callback_error is not None:
                    return callback_error
                token.raise_if_cancelled()
        return None

    callback_failed = asyncio.Event()

    async def pump_progress() -> Exception | None:
        while True:
            await state.progress_ready.wait()
            state.progress_ready.clear()
            failure = drain_progress(
                state=state,
                report_bytes=report_bytes,
                report_field=report_field,
                report_file_start=report_file_start,
                token=token,
                logger=logger,
            )
            if failure is not None or state.has_failed():
                callback_failed.set()
                return failure

    progress_task = create_ephemeral_task(pump_progress())

    def reported_callback_failure() -> Exception | None:
        return progress_task.result() if progress_task.done() else None

    cancelled = asyncio.Event()
    watcher = (
        create_cancellation_watch_task(token, cancelled, name="multipart-body-cancellation")
        if interrupt_body_on_cancellation
        else None
    )
    try:
        signals = (callback_failed, cancelled) if watcher is not None else (callback_failed,)
        result = await race_queue_operation_against_signals(
            read_body(), signals, timeout_seconds=None
        )
        callback_failure = reported_callback_failure()
        if callback_failure is not None:
            return callback_failure
        if result.outcome is QueueRaceOutcome.OPERATION_COMPLETED:
            return result.value
        state.raise_if_failed()
        token.raise_if_cancelled()
        raise StateError("Multipart cancellation completed without a cancelled token.")
    except TaskCancelledError:
        callback_failure = reported_callback_failure()
        if callback_failure is None:
            raise
        return callback_failure
    except ClientDisconnect as exception:
        raise TaskCancelledError(token.cancellation_id, "Client disconnected.") from exception
    finally:
        tasks = (progress_task, watcher) if watcher is not None else (progress_task,)
        await cancellation_cleanup(
            cancel_and_await(tasks, task_label="multipart body progress and cancellation"),
            retain_resources_until_complete=True,
            propagate_cancellation=True,
        )


async def finalize_parser_input(
    *,
    state: StreamingMultipartWorkerState,
    token: CancellationTokenProtocol,
    callback_error: Exception | None,
) -> None:
    if state.has_failed() or callback_error is not None:
        return
    await enqueue_chunk_or_fail(
        state=state,
        item=None,
        token=token,
        stall_message="Multipart parser stalled while finalizing request body.",
    )
