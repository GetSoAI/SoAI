"""SoAI - Bounded disk staging for file conversion [backend/core/files/conversion_staging.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import io
import os
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass, field
from functools import partial
from typing import TYPE_CHECKING, override

from core.concurrency.cancellation_cleanup import cancellation_cleanup
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.di.validation import require_dependencies
from core.errors.exceptions import (
    PayloadTooLargeError,
    SoAITimeoutError,
    StateError,
    ValidationError,
)
from core.files.temp_directory_scope import scoped_temp_directory
from core.files.temp_files import create_secure_temp_binary_handle
from core.filesystem.operation_errors import build_filesystem_operation_error
from core.hardware.reservation_claims import scoped_disk_reservation
from core.hardware.reservation_exceptions import (
    DISK_RESERVATION_OPERATION_EXCEPTIONS,
    preserve_primary_exception_cleanup_failure,
)
from core.hardware.reserved_writes import write_incrementally_reserved_bytes, write_reserved_bytes
from core.media.cancellation import await_media_operation
from core.validation.integers import is_positive_strict_int
from core.validation.strict_numbers import require_finite_float_strict

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Buffer, Callable, Coroutine, Mapping
    from io import BufferedRandom

    from core.concurrency.bounded_blocking import BoundedBlockingPool
    from core.concurrency.deadlines import MonotonicDeadline
    from core.concurrency.protocols import CancellationTokenProtocol
    from core.files.commit_receipt import FileCommitReceipt
    from core.hardware.protocols_storage import (
        BinaryWriteHandleProtocol,
        DiskSpaceReservationLeaseProtocol,
        DiskSpaceReservationProviderProtocol,
    )
    from core.types.json import JSONValue

__all__ = (
    "ConversionResources",
    "ConversionStageStream",
    "ConversionStageWriter",
    "ConvertedFile",
    "open_incremental_conversion_output",
    "open_reserved_conversion_output",
    "scoped_file_conversion",
)

_STAGE_FAILURES: tuple[type[BaseException], ...] = (
    asyncio.CancelledError,
    *DISK_RESERVATION_OPERATION_EXCEPTIONS,
)


@dataclass(frozen=True, slots=True)
class ConversionResources:
    pool: BoundedBlockingPool
    storage: DiskSpaceReservationProviderProtocol
    capacity: asyncio.BoundedSemaphore
    scratch_directory: str
    retain_workspace: bool = field(default=False, kw_only=True)

    def __post_init__(self) -> None:
        require_dependencies(
            owner="ConversionResources",
            pool=self.pool,
            storage=self.storage,
            capacity=self.capacity,
        )


@dataclass(frozen=True, slots=True)
class ConvertedFile:
    file_path: str
    size_bytes: int
    content_type: str
    metadata_changed: bool = field(default=False, kw_only=True)
    receipt: FileCommitReceipt | None = field(default=None, kw_only=True)


@dataclass(slots=True)
class ConversionStageWriter:
    handle: BufferedRandom
    maximum_bytes: int
    reservation: DiskSpaceReservationLeaseProtocol | None
    pool: BoundedBlockingPool
    deadline: MonotonicDeadline
    size_bytes: int = 0
    incremental_write: Callable[[BinaryWriteHandleProtocol, bytes], int] | None = None

    _write_lock: asyncio.Lock = field(default_factory=asyncio.Lock, init=False)

    def write_from_worker(self, data: bytes) -> int:
        if self.deadline.expired():
            raise TimeoutError("Conversion staging write timed out.")
        if len(data) > self.maximum_bytes - self.size_bytes:
            raise PayloadTooLargeError("The converted file exceeds its byte limit.")
        if self.incremental_write is None:
            written = write_reserved_bytes(self.handle, data, reservation=self.reservation)
        else:
            written = self.incremental_write(self.handle, data)
        self.size_bytes += written
        return written

    async def write(self, data: bytes) -> None:
        async with asyncio.timeout(self.deadline.remaining_seconds()), self._write_lock:
            await run_joined_thread_call(
                self.write_from_worker,
                data,
                pool=self.pool,
                admission_deadline=self.deadline,
                task_name="conversion-stage-write",
                retain_resources_until_complete=True,
                preserve_cancellation_requests=True,
            )

    async def verify_size(self) -> None:
        async with asyncio.timeout(self.deadline.remaining_seconds()), self._write_lock:
            information = await run_joined_thread_call(
                os.fstat,
                self.handle.fileno(),
                pool=self.pool,
                admission_deadline=self.deadline,
                task_name="conversion-stage-verify-size",
                retain_resources_until_complete=True,
                preserve_cancellation_requests=True,
            )
            if information.st_size != self.size_bytes:
                raise StateError("The staged file size differs from the completed writes.")


class ConversionStageStream(io.RawIOBase):
    def __init__(self, output: ConversionStageWriter, checkpoint: Callable[[], None]) -> None:
        super().__init__()
        self._output = output
        self._checkpoint = checkpoint

    @override
    def writable(self) -> bool:
        return True

    @override
    def write(self, data: Buffer) -> int:
        self._checkpoint()
        return self._output.write_from_worker(bytes(data))


@asynccontextmanager
async def _open_conversion_stage(
    directory: str,
    suffix: str,
    *,
    pool: BoundedBlockingPool,
    deadline: MonotonicDeadline,
) -> AsyncGenerator[tuple[BufferedRandom, str]]:
    target, path = await run_joined_thread_call(
        partial(
            create_secure_temp_binary_handle,
            directory=directory,
            prefix="converted-",
            suffix=suffix,
        ),
        task_name="conversion-stage-create",
        pool=pool,
        admission_deadline=deadline,
        retain_resources_until_complete=True,
        preserve_cancellation_requests=True,
        cancelled_result_cleanup=lambda result: result[0].close(),
        cancelled_result_cleanup_pool=pool,
    )
    primary: BaseException | None = None
    try:
        yield target, path
    except _STAGE_FAILURES as exception:
        primary = exception
        raise
    finally:
        try:
            await cancellation_cleanup(
                run_joined_thread_call(
                    target.close,
                    pool=pool,
                    task_name="conversion-stage-close",
                    retain_resources_until_complete=True,
                ),
                retain_resources_until_complete=True,
            )
        except DISK_RESERVATION_OPERATION_EXCEPTIONS as exception:
            preserve_primary_exception_cleanup_failure(
                primary, exception, cleanup_action="Close staged conversion"
            )


@asynccontextmanager
async def open_reserved_conversion_output(
    directory: str,
    suffix: str,
    *,
    maximum_bytes: int,
    storage: DiskSpaceReservationProviderProtocol,
    pool: BoundedBlockingPool,
    deadline: MonotonicDeadline,
    operation: str = "file-conversion",
    reservation_multiplier: int = 1,
    reservation_details: Mapping[str, JSONValue] | None = None,
    scratch_prefix: str | None = None,
) -> AsyncGenerator[tuple[ConversionStageWriter, str]]:
    if not is_positive_strict_int(maximum_bytes):
        raise ValidationError("Conversion staging requires a positive byte limit.")
    if not is_positive_strict_int(reservation_multiplier):
        raise ValidationError("Conversion staging requires a positive reservation multiplier.")
    async with (
        scoped_disk_reservation(
            storage,
            path=directory,
            required_bytes=maximum_bytes * reservation_multiplier,
            operation=operation,
            details=reservation_details,
            pool=pool,
            deadline=deadline,
        ) as reservation,
        AsyncExitStack() as lifetime,
    ):
        workspace = directory
        if scratch_prefix is not None:
            workspace = await lifetime.enter_async_context(
                scoped_temp_directory(
                    directory=directory,
                    prefix=scratch_prefix,
                    operation_label=operation,
                    pool=pool,
                    deadline=deadline,
                )
            )
        handle, path = await lifetime.enter_async_context(
            _open_conversion_stage(workspace, suffix, pool=pool, deadline=deadline)
        )
        yield ConversionStageWriter(handle, maximum_bytes, reservation, pool, deadline), path


@asynccontextmanager
async def open_incremental_conversion_output(
    directory: str,
    suffix: str,
    *,
    maximum_bytes: int,
    storage: DiskSpaceReservationProviderProtocol,
    pool: BoundedBlockingPool,
    deadline: MonotonicDeadline,
    operation: str,
) -> AsyncGenerator[tuple[ConversionStageWriter, str]]:
    if not is_positive_strict_int(maximum_bytes):
        raise ValidationError("Conversion staging requires a positive byte limit.")
    async with _open_conversion_stage(directory, suffix, pool=pool, deadline=deadline) as stage:
        handle, path = stage
        yield ConversionStageWriter(
            handle,
            maximum_bytes,
            None,
            pool,
            deadline,
            incremental_write=partial(
                write_incrementally_reserved_bytes,
                storage=storage,
                directory=directory,
                operation=operation,
            ),
        ), path


@asynccontextmanager
async def scoped_file_conversion[Result: ConvertedFile](
    prepare: Callable[[str], Coroutine[None, None, Result]],
    *,
    resources: ConversionResources,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
) -> AsyncGenerator[Result]:
    require_finite_float_strict(
        deadline.deadline_monotonic, error_message="File conversion requires a finite deadline."
    )
    cancellation.raise_if_cancelled()
    if deadline.expired():
        raise SoAITimeoutError("File conversion timed out.")

    async with AsyncExitStack() as lifetime:

        async def prepare_with_capacity() -> Result:
            await lifetime.enter_async_context(resources.capacity)
            if resources.retain_workspace:
                return await prepare(resources.scratch_directory)
            scratch = await lifetime.enter_async_context(
                scoped_temp_directory(
                    directory=resources.scratch_directory,
                    prefix="file-conversion-",
                    operation_label="file-conversion",
                    pool=resources.pool,
                    deadline=deadline,
                )
            )
            return await prepare(scratch)

        try:
            result = await await_media_operation(
                prepare_with_capacity(),
                cancellation,
                extraction_deadline=deadline.deadline_monotonic,
            )
        except TimeoutError as error:
            raise SoAITimeoutError("File conversion timed out.") from error
        except OSError as error:
            raise build_filesystem_operation_error(error) from error
        cancellation.raise_if_cancelled()
        if deadline.expired():
            raise SoAITimeoutError("File conversion timed out.")
        yield result
