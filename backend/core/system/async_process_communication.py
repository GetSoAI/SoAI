"""SoAI - Bounded subprocess communication and exit ownership [backend/core/system/async_process_communication.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator, AsyncIterable, Awaitable, Callable
from contextlib import aclosing
from functools import partial

from core.concurrency.async_iterators import close_async_iterator_if_supported
from core.concurrency.cancellation_cleanup import (
    run_idempotent_current_task_operation,
    wait_for_task_completion,
)
from core.concurrency.ephemeral_tasks import create_ephemeral_task, spawn_ephemeral_task
from core.concurrency.task_groups import cancel_and_await
from core.errors.exceptions import ProcessError
from core.errors.unexpected_exceptions import HANDLED_RUNTIME_EXCEPTIONS
from core.logging.trace import get_logger
from core.process.termination import terminate_subprocess_gracefully
from core.system.async_command_streams import AsyncProcessWithOwnedPipes
from core.system.async_process_spawning import wait_for_async_process_exit
from core.system.bounded_stream_capture import capture_bounded_stream, capture_stream_tail
from core.timing.constants import SHORT_POLL_INTERVAL_SEC

__all__ = ("communicate_owned_process", "terminate_and_drain_async_process")

LOGGER_NAME = "SoAI.core.system.async_process_communication"
_STDIN_CHUNK_BYTES = 65_536


async def terminate_and_drain_async_process(
    process: asyncio.subprocess.Process,
    *,
    operation: str,
    communication: asyncio.Task[tuple[bytes, bytes]] | None = None,
    retain_process_until_exit: bool = True,
) -> None:
    if (
        communication is not None
        and communication.done()
        and not communication.cancelled()
        and communication.exception() is None
    ):
        return
    writer = process.stdin
    if writer is not None and writer.transport.get_write_buffer_size():
        writer.transport.abort()
    await cancel_and_await((communication,))
    drain = create_ephemeral_task(
        _discard_until_process_exits(process),
        name="core.system.async-process-capture-drain",
        log_exceptions=False,
    )
    cleanup_deferred = False
    try:
        if process.returncode is None:
            await _terminate_owned(process, operation=operation)
    except ProcessError:
        if not retain_process_until_exit and process.returncode is None:
            spawn_ephemeral_task(
                _join_discard(drain),
                name="core.system.async-process-deferred-drain",
            )
            cleanup_deferred = True
        raise
    finally:
        if not cleanup_deferred:
            await _join_discard(drain)


async def _join_discard(drain: asyncio.Task[None]) -> None:
    await wait_for_task_completion(drain, retain_resources_until_complete=True)
    drain.result()


async def _discard_until_process_exits(process: asyncio.subprocess.Process) -> None:
    communication = create_ephemeral_task(
        communicate_owned_process(process, None, discard_output=True),
        name="core.system.async-process-discard-output",
        log_exceptions=False,
    )
    try:
        await _wait_for_process_exit_observation(process)
    finally:
        if isinstance(process, AsyncProcessWithOwnedPipes):
            process.close_output_pipes()
            await wait_for_task_completion(communication, retain_resources_until_complete=True)
            if not communication.cancelled():
                communication.exception()
        else:
            await cancel_and_await((communication,))
    writer = process.stdin
    if writer is not None:
        try:
            await writer.wait_closed()
        except (BrokenPipeError, ConnectionResetError):
            return


async def communicate_owned_process(
    process: asyncio.subprocess.Process,
    stdin_bytes: bytes | None,
    *,
    stdin_chunks: AsyncIterable[bytes] | None = None,
    timeout: float | None = None,
    max_stdout_bytes: int | None = None,
    stderr_tail_bytes: int | None = None,
    discard_output: bool = False,
    stdout_sink: Callable[[bytes], Awaitable[None]] | None = None,
    sink_batch_bytes: int | None = None,
) -> tuple[bytes, bytes]:
    if process.stdout is None or process.stderr is None:
        raise ProcessError("Captured subprocess output pipes are unavailable.")
    input_task: asyncio.Task[None] | None = None
    output_task: asyncio.Task[bytes] | None = None
    error_task: asyncio.Task[bytes] | None = None
    try:
        input_task = create_ephemeral_task(
            _feed_process_stdin(process.stdin, stdin_bytes, stdin_chunks, timeout=timeout),
            name="core.system.async-process-capture-stdin",
            log_exceptions=False,
        )
        output_task = create_ephemeral_task(
            (
                capture_stream_tail(process.stdout, 16384)
                if discard_output
                else capture_bounded_stream(
                    process.stdout,
                    max_stdout_bytes,
                    sink=stdout_sink,
                    sink_batch_bytes=sink_batch_bytes,
                )
            ),
            name="core.system.async-process-capture-stdout",
            log_exceptions=False,
        )
        error_task = create_ephemeral_task(
            capture_stream_tail(process.stderr, 16384 if discard_output else stderr_tail_bytes),
            name="core.system.async-process-capture-stderr",
            log_exceptions=False,
        )
        await asyncio.gather(input_task, output_task, error_task, return_exceptions=False)
        await wait_for_async_process_exit(process)
        return output_task.result(), error_task.result()
    finally:
        await run_idempotent_current_task_operation(
            partial(cancel_and_await, (input_task,)), restore_cancellation_requests=False
        )
        await run_idempotent_current_task_operation(
            partial(cancel_and_await, (output_task, error_task)),
            restore_cancellation_requests=False,
        )


async def _stdin_chunks(content: bytes | None) -> AsyncGenerator[memoryview]:
    if content is not None:
        with memoryview(content) as view:
            for offset in range(0, len(view), _STDIN_CHUNK_BYTES):
                yield view[offset : offset + _STDIN_CHUNK_BYTES]


async def _feed_process_stdin(
    writer: asyncio.StreamWriter | None,
    stdin_bytes: bytes | None,
    stdin_chunks: AsyncIterable[bytes] | None,
    *,
    timeout: float | None,
) -> None:
    if writer is None:
        return
    async with aclosing(_stdin_chunks(stdin_bytes)) as buffered:
        chunks = aiter(stdin_chunks) if stdin_chunks is not None else buffered
        try:
            async with asyncio.timeout(timeout):
                async for chunk in chunks:
                    try:
                        writer.write(chunk)
                        await writer.drain()
                    except (BrokenPipeError, ConnectionResetError):
                        return
        finally:
            writer.close()
            if stdin_chunks is not None:
                await close_async_iterator_if_supported(chunks)


async def _terminate_owned(process: asyncio.subprocess.Process, *, operation: str) -> None:
    try:
        try:
            await run_idempotent_current_task_operation(
                partial(
                    terminate_subprocess_gracefully,
                    process,
                    logger=get_logger(LOGGER_NAME),
                    operation=operation,
                ),
                restore_cancellation_requests=False,
            )
        finally:
            if process.returncode is None:
                await run_idempotent_current_task_operation(
                    partial(
                        wait_for_async_process_exit, process, timeout_sec=0, kill_on_timeout=True
                    ),
                    restore_cancellation_requests=False,
                )
    except HANDLED_RUNTIME_EXCEPTIONS as exception:
        raise ProcessError(
            "Subprocess cleanup failed before its exit was verified.",
            operation=operation,
            cause=exception,
        ) from exception


async def _wait_for_process_exit_observation(process: asyncio.subprocess.Process) -> None:
    while process.returncode is None:
        await asyncio.sleep(SHORT_POLL_INTERVAL_SEC)
