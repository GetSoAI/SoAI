"""SoAI - Reserved snapshots for file conversion [backend/core/files/conversion_source.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from contextlib import nullcontext
from functools import partial
from threading import Event
from typing import TYPE_CHECKING

from core.concurrency.cancellation import check_cancellation_deadline
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exceptions import PayloadTooLargeError, StateError, ValidationError
from core.files.content_snapshot import FileSnapshot, capture_file_snapshot
from core.files.conversion_staging import (
    ConvertedFile,
    open_incremental_conversion_output,
    scoped_file_conversion,
)
from core.files.file_identity import FileIdentity
from core.hardware.reservation_claims import claim_reserved_write

if TYPE_CHECKING:
    from collections.abc import Callable
    from contextlib import AbstractAsyncContextManager

    from core.concurrency.deadlines import MonotonicDeadline
    from core.concurrency.protocols import CancellationTokenProtocol
    from core.files.commit_receipt import FileCommitReceipt
    from core.files.conversion_staging import ConversionResources, ConversionStageWriter
    from core.files.protocols import DescriptorConversionLimitsProtocol
    from core.hardware.protocols_storage import DiskSpaceReservationProviderProtocol

__all__ = ("capture_conversion_source", "convert_original_file", "convert_staged_descriptor")


def capture_conversion_source(
    descriptor: int,
    directory: str,
    *,
    suffix: str,
    maximum_bytes: int,
    storage: DiskSpaceReservationProviderProtocol,
    cancellation: CancellationTokenProtocol,
    deadline: MonotonicDeadline,
    operation: str,
    allow_empty: bool = True,
    on_committed: Callable[[FileCommitReceipt], None] | None = None,
) -> FileSnapshot:
    cancellation.raise_if_cancelled()
    identity = FileIdentity.from_stat(os.fstat(descriptor))
    if not identity.is_regular_file:
        raise ValidationError("Conversion requires a regular input file.")
    if identity.size == 0 and not allow_empty:
        raise ValidationError("The conversion source is empty.")
    if identity.size > maximum_bytes:
        raise PayloadTooLargeError("The conversion source exceeds its input byte limit.")
    with (
        storage.reserve_disk_space(
            path=directory, required_bytes=identity.size, operation=operation
        )
        if identity.size
        else nullcontext(None)
    ) as reservation:
        return capture_file_snapshot(
            descriptor=descriptor,
            directory=directory,
            suffix=suffix,
            maximum_bytes=maximum_bytes,
            expected_size=identity.size,
            cancellation=cancellation,
            deadline=deadline,
            on_chunk_write_scope=lambda byte_count: claim_reserved_write(
                reservation, size_bytes=byte_count
            ),
            durability="temporary" if on_committed is None else "directory",
            on_committed=on_committed,
        )


async def _stage_conversion_source(
    descriptor: int,
    directory: str,
    *,
    suffix: str,
    maximum_bytes: int,
    resources: ConversionResources,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
    operation: str,
    on_committed: Callable[[FileCommitReceipt], None] | None = None,
) -> FileSnapshot:
    def cancel_capture() -> None:
        cancellation.cancel("File conversion was cancelled.")

    return await run_joined_thread_call(
        partial(
            capture_conversion_source,
            descriptor,
            directory,
            suffix=suffix,
            maximum_bytes=maximum_bytes,
            storage=resources.storage,
            cancellation=cancellation,
            deadline=deadline,
            operation=operation,
            on_committed=on_committed,
        ),
        task_name="conversion-capture",
        pool=resources.pool,
        admission_deadline=deadline,
        retain_resources_until_complete=True,
        preserve_cancellation_requests=True,
        on_cancel=cancel_capture,
    )


async def _prepare_descriptor_conversion(
    directory: str,
    *,
    descriptor: int,
    file_type: tuple[str, str],
    limits: DescriptorConversionLimitsProtocol,
    resources: ConversionResources,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
    operation: str,
    convert: Callable[[str, ConversionStageWriter, str, Callable[[], None]], bool],
) -> ConvertedFile:
    stopped = Event()

    def checkpoint() -> None:
        check_cancellation_deadline(stopped, deadline, operation=operation)
        cancellation.raise_if_cancelled()

    captured = await _stage_conversion_source(
        descriptor,
        directory,
        suffix=".input",
        maximum_bytes=limits.input_bytes,
        resources=resources,
        deadline=deadline,
        cancellation=cancellation,
        operation=operation,
    )
    suffix, content_type = file_type
    async with open_incremental_conversion_output(
        directory,
        suffix,
        maximum_bytes=limits.output_bytes,
        storage=resources.storage,
        pool=resources.pool,
        deadline=deadline,
        operation=operation,
    ) as (output, output_path):
        result = await run_joined_thread_call(
            convert,
            captured.content.file_path,
            output,
            output_path,
            checkpoint,
            task_name="conversion-write",
            pool=resources.pool,
            admission_deadline=deadline,
            retain_resources_until_complete=True,
            preserve_cancellation_requests=True,
            on_cancel=stopped.set,
        )
        await output.verify_size()
        return ConvertedFile(output_path, output.size_bytes, content_type, metadata_changed=result)


def convert_original_file(
    descriptor: int,
    *,
    suffix: str,
    content_type: str,
    maximum_bytes: int,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
    resources: ConversionResources,
) -> AbstractAsyncContextManager[ConvertedFile]:
    async def prepare(directory: str) -> ConvertedFile:
        receipts: list[FileCommitReceipt] = []
        snapshot = await _stage_conversion_source(
            descriptor,
            directory,
            suffix=suffix,
            maximum_bytes=maximum_bytes,
            resources=resources,
            deadline=deadline,
            cancellation=cancellation,
            operation="file conversion copy",
            on_committed=receipts.append,
        )
        if len(receipts) != 1:
            raise StateError("The conversion copy has no verified staging receipt.")
        return ConvertedFile(
            snapshot.content.file_path,
            snapshot.content.size_bytes,
            content_type,
            receipt=receipts[0],
        )

    return scoped_file_conversion(
        prepare, resources=resources, deadline=deadline, cancellation=cancellation
    )


def convert_staged_descriptor(
    descriptor: int,
    file_type: tuple[str, str],
    operation: str,
    convert: Callable[[str, ConversionStageWriter, str, Callable[[], None]], bool],
    *,
    limits: DescriptorConversionLimitsProtocol,
    resources: ConversionResources,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
) -> AbstractAsyncContextManager[ConvertedFile]:
    return scoped_file_conversion(
        partial(
            _prepare_descriptor_conversion,
            descriptor=descriptor,
            file_type=file_type,
            limits=limits,
            resources=resources,
            deadline=deadline,
            cancellation=cancellation,
            operation=operation,
            convert=convert,
        ),
        resources=resources,
        deadline=deadline,
        cancellation=cancellation,
    )
