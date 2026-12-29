"""SoAI - Cancellable async command capture [backend/core/system/async_process_capture.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterable, Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.concurrency.bounded_blocking import admit_bounded_blocking_call
from core.concurrency.cancellation_cleanup import (
    cancellation_cleanup,
    deliver_pending_cancellation,
    wait_for_task_completion,
)
from core.concurrency.deadlines import deadline_after, earliest_deadline
from core.concurrency.ephemeral_tasks import create_ephemeral_task
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exception_logging import log_handled_exception
from core.errors.exceptions import ValidationError
from core.errors.unexpected_exceptions import HANDLED_RUNTIME_EXCEPTIONS
from core.logging.trace import get_logger
from core.system.async_process_communication import (
    communicate_owned_process,
    terminate_and_drain_async_process,
)
from core.system.async_process_spawning import (
    normalize_async_process_argv,
    spawn_prepared_async_process,
)
from core.system.commands import CommandResult
from core.system.subprocess_platform import (
    resolve_subprocess_launch_options,
    windows_no_window_creationflags,
)
from core.validation.strict_numbers import require_positive_int_strict

if TYPE_CHECKING:
    from core.concurrency.bounded_blocking import BoundedBlockingPool
    from core.concurrency.deadlines import MonotonicDeadline
    from core.system.commands import CommandStartupFailure
    from core.system.subprocess_platform import SubprocessLaunchOptions

__all__ = (
    "BinaryCommandResult",
    "run_argv_capture_async",
    "run_argv_capture_bytes_async",
    "terminate_and_drain_async_process",
)


LOGGER_NAME = "SoAI.core.system.async_process_capture"
OPERATION_CAPTURE_CLEANUP = "core.system.async_process_capture.cleanup"


@dataclass(frozen=True, slots=True)
class BinaryCommandResult:
    stdout: bytes
    stderr: bytes
    return_code: int
    timed_out: bool = False
    diagnostic: str | None = None
    startup_failure: CommandStartupFailure | None = None


async def run_argv_capture_async(
    argv: Sequence[str],
    *,
    timeout: float | None,
    deadline: MonotonicDeadline | None = None,
    stdin_text: str | None = None,
    env: Mapping[str, str] | None = None,
    cwd: str | None = None,
    encoding: str = "utf-8",
    errors: str = "replace",
    check_acquisition: Callable[[], None] | None = None,
    preparation_pool: BoundedBlockingPool | None = None,
    max_stdout_bytes: int | None = None,
    stderr_tail_bytes: int | None = None,
    retain_process_until_exit: bool = True,
) -> CommandResult:
    result = await _capture_process(
        argv,
        timeout=timeout,
        deadline=deadline,
        stdin_bytes=None if stdin_text is None else stdin_text.encode(encoding, errors=errors),
        stdin_descriptor=None,
        env=env,
        cwd=cwd,
        check_acquisition=check_acquisition,
        preparation_pool=preparation_pool,
        max_stdout_bytes=max_stdout_bytes,
        stderr_tail_bytes=stderr_tail_bytes,
        retain_process_until_exit=retain_process_until_exit,
    )
    return CommandResult(
        stdout=result.stdout.decode(encoding, errors=errors),
        stderr=result.diagnostic or result.stderr.decode(encoding, errors=errors),
        return_code=result.return_code,
        timed_out=result.timed_out,
        startup_failure=result.startup_failure,
    )


async def run_argv_capture_bytes_async(
    argv: Sequence[str],
    *,
    stdin_descriptor: int | None = None,
    stdin_bytes: bytes | None = None,
    stdin_chunks: AsyncIterable[bytes] | None = None,
    timeout: float | None = None,
    deadline: MonotonicDeadline | None = None,
    cwd: str | None = None,
    max_stdout_bytes: int | None,
    stderr_tail_bytes: int,
    preparation_pool: BoundedBlockingPool | None = None,
    stdout_sink: Callable[[bytes], Awaitable[None]] | None = None,
    sink_batch_bytes: int | None = None,
) -> BinaryCommandResult:
    if sum(source is not None for source in (stdin_descriptor, stdin_bytes, stdin_chunks)) > 1:
        raise ValidationError("Binary capture accepts only one input source.")
    if max_stdout_bytes is None and stdout_sink is None:
        raise ValidationError("Unbounded binary output requires a streaming sink.")
    return await _capture_process(
        argv,
        stdin_descriptor=stdin_descriptor,
        stdin_bytes=stdin_bytes,
        stdin_chunks=stdin_chunks,
        timeout=timeout,
        deadline=deadline,
        env=None,
        cwd=cwd,
        preparation_pool=preparation_pool,
        max_stdout_bytes=max_stdout_bytes,
        stderr_tail_bytes=stderr_tail_bytes,
        stdout_sink=stdout_sink,
        sink_batch_bytes=sink_batch_bytes,
    )


async def _capture_process(
    argv: Sequence[str],
    *,
    timeout: float | None,
    deadline: MonotonicDeadline | None,
    stdin_bytes: bytes | None,
    stdin_descriptor: int | None,
    env: Mapping[str, str] | None,
    cwd: str | None,
    check_acquisition: Callable[[], None] | None = None,
    preparation_pool: BoundedBlockingPool | None,
    max_stdout_bytes: int | None,
    stderr_tail_bytes: int | None,
    stdin_chunks: AsyncIterable[bytes] | None = None,
    retain_process_until_exit: bool = True,
    stdout_sink: Callable[[bytes], Awaitable[None]] | None = None,
    sink_batch_bytes: int | None = None,
) -> BinaryCommandResult:
    for limit in (max_stdout_bytes, stderr_tail_bytes):
        if limit is not None:
            require_positive_int_strict(
                limit, error_message="Capture byte limits must be positive."
            )
    execution_timeout = None if timeout is None else max(0.1, float(timeout))
    relative_deadline = None if execution_timeout is None else deadline_after(execution_timeout)
    deadline = earliest_deadline(deadline, relative_deadline)
    argv_list = normalize_async_process_argv(argv)
    process: asyncio.subprocess.Process | None = None
    creation: asyncio.Task[asyncio.subprocess.Process] | None = None
    preparation: asyncio.Future[SubprocessLaunchOptions] | None = None
    communication: asyncio.Task[tuple[bytes, bytes]] | None = None
    cancellation: asyncio.CancelledError | None = None
    try:
        async with asyncio.timeout_at(None if deadline is None else deadline.deadline_monotonic):
            try:
                preparation = (
                    create_ephemeral_task(
                        run_joined_thread_call(
                            resolve_subprocess_launch_options,
                            argv_list,
                            cwd,
                            env,
                            task_name="core.system.async-process-capture-options",
                            retain_resources_until_complete=True,
                        ),
                        name="core.system.async-process-capture-preparation",
                        log_exceptions=False,
                    )
                    if preparation_pool is None
                    else await admit_bounded_blocking_call(
                        preparation_pool,
                        resolve_subprocess_launch_options,
                        argv_list,
                        cwd,
                        env,
                        check_admission=check_acquisition,
                        deadline=deadline,
                    )
                )
                launch_options = await asyncio.shield(preparation)

                async def acquire() -> asyncio.subprocess.Process:
                    if check_acquisition is not None:
                        check_acquisition()
                    return await spawn_prepared_async_process(
                        argv_list,
                        launch_options=launch_options,
                        stdin=(
                            stdin_descriptor
                            if stdin_descriptor is not None
                            else (
                                asyncio.subprocess.PIPE
                                if stdin_bytes is not None or stdin_chunks is not None
                                else asyncio.subprocess.DEVNULL
                            )
                        ),
                        stdout=asyncio.subprocess.PIPE,
                        stderr=asyncio.subprocess.PIPE,
                        creationflags=windows_no_window_creationflags(),
                        deadline=deadline,
                    )

                creation = create_ephemeral_task(
                    acquire(),
                    name="core.system.async-process-capture-spawn",
                    log_exceptions=False,
                )
                acquired_process = await asyncio.shield(creation)
                process = acquired_process
            except FileNotFoundError as exception:
                return BinaryCommandResult(
                    stdout=b"",
                    return_code=127,
                    stderr=b"",
                    diagnostic=f"Command not found: {exception}",
                    timed_out=False,
                    startup_failure="not_found",
                )
            except OSError as exception:
                if (
                    isinstance(exception, TimeoutError)
                    and deadline is not None
                    and deadline.expired()
                ):
                    raise
                return BinaryCommandResult(
                    stdout=b"",
                    return_code=127,
                    stderr=b"",
                    diagnostic=f"Command could not start: {exception}",
                    timed_out=False,
                    startup_failure=(
                        "permission_denied"
                        if isinstance(exception, PermissionError)
                        else "unavailable"
                    ),
                )
            communication = create_ephemeral_task(
                communicate_owned_process(
                    acquired_process,
                    stdin_bytes,
                    stdin_chunks=stdin_chunks,
                    timeout=None if deadline is None else deadline.remaining_seconds(),
                    max_stdout_bytes=max_stdout_bytes,
                    stderr_tail_bytes=stderr_tail_bytes,
                    stdout_sink=stdout_sink,
                    sink_batch_bytes=sink_batch_bytes,
                ),
                name="core.system.async-process-capture-communication",
                log_exceptions=False,
            )
            stdout_bytes, stderr_bytes = await asyncio.shield(communication)
            return BinaryCommandResult(
                stdout=stdout_bytes,
                return_code=int(acquired_process.returncode or 0),
                stderr=stderr_bytes,
                timed_out=False,
            )
    except TimeoutError:
        diagnostic = (
            f"Timeout after {timeout}s"
            if deadline is relative_deadline and timeout is not None
            else "Command deadline expired."
        )
        return BinaryCommandResult(
            stdout=b"",
            return_code=124,
            stderr=b"",
            diagnostic=diagnostic,
            timed_out=True,
        )
    except asyncio.CancelledError as exception:
        cancellation = exception
        raise
    finally:
        try:
            await cancellation_cleanup(
                _finish_capture(
                    process,
                    creation=creation,
                    communication=communication,
                    preparation=preparation if preparation_pool is None else None,
                    retain_process_until_exit=retain_process_until_exit,
                ),
                retain_resources_until_complete=True,
            )
        except HANDLED_RUNTIME_EXCEPTIONS as failure:
            if cancellation is None:
                raise
            cancellation.add_note(f"Subprocess cleanup failed ({type(failure).__name__}).")
            log_handled_exception(
                get_logger(LOGGER_NAME),
                failure,
                message="Subprocess cleanup failed during capture cancellation.",
                operation=OPERATION_CAPTURE_CLEANUP,
            )
        if cancellation is None:
            await deliver_pending_cancellation()


async def _finish_capture(
    process: asyncio.subprocess.Process | None,
    *,
    creation: asyncio.Task[asyncio.subprocess.Process] | None,
    communication: asyncio.Task[tuple[bytes, bytes]] | None,
    preparation: asyncio.Future[SubprocessLaunchOptions] | None,
    retain_process_until_exit: bool,
) -> None:
    if preparation is not None:
        await wait_for_task_completion(preparation, retain_resources_until_complete=True)
        if not preparation.cancelled():
            preparation.exception()
    if process is None and creation is not None:
        await wait_for_task_completion(creation, retain_resources_until_complete=True)
        if not creation.cancelled() and creation.exception() is None:
            process = creation.result()
    if process is not None:
        await terminate_and_drain_async_process(
            process,
            operation=OPERATION_CAPTURE_CLEANUP,
            communication=communication,
            retain_process_until_exit=retain_process_until_exit,
        )
