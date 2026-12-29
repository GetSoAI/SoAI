"""SoAI - Temp-file capture and replay for deduplicated binary streams [backend/orchestrator/execution/binary_dedup_replay.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import io
import os
from collections.abc import AsyncGenerator, Awaitable
from contextlib import aclosing
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.concurrency.cancellation_cleanup import uncancel_and_wait
from core.concurrency.deadlines import deadline_after, earliest_deadline
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.files.temp_files import create_secure_temp_file_descriptor
from core.filesystem.file_sync import flush_and_fsync_file
from core.filesystem.open_files import open_binary
from core.logging.protocols import TraceLogger
from core.tasks.task import Task
from orchestrator.execution.stream_delivery import deliver_stream_chunk
from orchestrator.execution.streaming import ChunkDeliveryTimeoutError

if TYPE_CHECKING:
    from core.orchestrator.protocols_queue import OrchestratorQueueProtocol

__all__ = (
    "BinaryReplayRecorder",
    "iter_binary_replay_file",
    "replay_binary_replay_file",
)

BINARY_DEDUP_REPLAY_CHUNK_SIZE = 64 * 1024


def _create_binary_replay_file(temp_directory: str) -> tuple[io.BufferedWriter, str]:
    file_descriptor, temp_path = create_secure_temp_file_descriptor(
        directory=temp_directory,
        prefix="tmptts_dedup_",
        suffix=".bin",
    )
    try:
        file_handle = os.fdopen(file_descriptor, "wb")
    except OSError:
        try:
            os.close(file_descriptor)
        except OSError as close_exception:
            _ = close_exception
        try:
            os.remove(temp_path)
        except FileNotFoundError as remove_exception:
            _ = remove_exception
        raise
    if not isinstance(file_handle, io.BufferedWriter):
        file_handle.close()
        os.remove(temp_path)
        raise OSError("Binary replay writer could not be opened.")
    return file_handle, temp_path


def _flush_and_close(file_handle: io.BufferedWriter) -> None:
    flush_exception: OSError | None = None
    try:
        flush_and_fsync_file(file_handle)
    except OSError as exception:
        flush_exception = exception
    file_handle.close()
    if flush_exception is not None:
        raise flush_exception


def _close_and_remove_binary_replay_file(
    file_handle: io.BufferedWriter,
    temp_path: str,
) -> None:
    close_exception: OSError | None = None
    try:
        file_handle.close()
    except OSError as exception:
        close_exception = exception
    try:
        os.remove(temp_path)
    except FileNotFoundError as exception:
        _ = exception
    if close_exception is not None:
        raise close_exception


async def _await_blocking_file_io(
    awaitable: Awaitable[int | None],
    *,
    timeout_sec: float,
) -> None:
    async def await_io() -> None:
        _ = await awaitable

    io_task = asyncio.create_task(
        await_io(),
        name="orchestrator.execution.binary_dedup_replay.file_io",
    )
    try:
        return await asyncio.wait_for(asyncio.shield(io_task), timeout=timeout_sec)
    except TimeoutError:
        await uncancel_and_wait(io_task, retain_resources_until_complete=True)
        raise
    except asyncio.CancelledError:
        await uncancel_and_wait(io_task, retain_resources_until_complete=True)
        raise


@dataclass(slots=True)
class BinaryReplayRecorder:
    temp_path: str
    _file_handle: io.BufferedWriter

    @classmethod
    async def create(cls, temp_directory: str) -> BinaryReplayRecorder:
        file_handle, temp_path = await run_joined_thread_call(
            _create_binary_replay_file,
            temp_directory,
            task_name="create-binary-replay-file",
            retain_resources_until_complete=True,
            preserve_cancellation_requests=True,
            cancelled_result_cleanup=lambda opened: _close_and_remove_binary_replay_file(*opened),
        )
        return cls(temp_path=temp_path, _file_handle=file_handle)

    @property
    def output(self) -> io.BufferedWriter:
        return self._file_handle

    async def write_chunk(self, chunk_bytes: bytes, *, timeout_sec: float) -> None:
        await _await_blocking_file_io(
            asyncio.to_thread(self._file_handle.write, chunk_bytes),
            timeout_sec=timeout_sec,
        )

    async def finalize(self, *, timeout_sec: float) -> str:
        await _await_blocking_file_io(
            asyncio.to_thread(_flush_and_close, self._file_handle),
            timeout_sec=timeout_sec,
        )
        return self.temp_path

    async def discard(self) -> None:
        await uncancel_and_wait(
            asyncio.to_thread(
                _close_and_remove_binary_replay_file,
                self._file_handle,
                self.temp_path,
            ),
            retain_resources_until_complete=True,
        )


async def replay_binary_replay_file(
    *,
    task: Task,
    temp_path: str,
    streaming_chunk_delivery_timeout: float,
    logger: TraceLogger,
    attempt_queue: OrchestratorQueueProtocol | None = None,
    replay_window_seconds: float | None = None,
) -> None:
    budget = (
        task.require_orchestration_context().execution_budget if attempt_queue is not None else None
    )
    deadline = earliest_deadline(
        deadline_after(replay_window_seconds) if replay_window_seconds is not None else None,
        budget.caller_deadline if budget is not None else None,
    )
    async with aclosing(iter_binary_replay_file(temp_path)) as chunks:
        async for chunk_bytes in chunks:
            timeout = streaming_chunk_delivery_timeout
            if deadline is not None:
                timeout = min(timeout, deadline.remaining_seconds())
                if timeout <= 0:
                    raise ChunkDeliveryTimeoutError(0)
            await deliver_stream_chunk(
                task=task,
                chunk_bytes=chunk_bytes,
                streaming_chunk_delivery_timeout=timeout,
                attempt_queue=attempt_queue,
                operation="orchestrator.propagate_dedup_result.binary_replay",
                logger=logger,
            )


async def iter_binary_replay_file(temp_path: str) -> AsyncGenerator[bytes]:
    file_handle = await run_joined_thread_call(
        open_binary,
        temp_path,
        task_name="open-binary-replay-file",
        retain_resources_until_complete=True,
        preserve_cancellation_requests=True,
        cancelled_result_cleanup=lambda opened: opened.close(),
    )
    try:
        while True:
            chunk_bytes = await run_joined_thread_call(
                file_handle.read,
                BINARY_DEDUP_REPLAY_CHUNK_SIZE,
                task_name="read-binary-replay-chunk",
                retain_resources_until_complete=True,
                preserve_cancellation_requests=True,
            )
            if not chunk_bytes:
                break
            yield chunk_bytes
    finally:
        await uncancel_and_wait(
            asyncio.to_thread(file_handle.close), retain_resources_until_complete=True
        )
