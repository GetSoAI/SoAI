"""SoAI - Safe tar.zst extraction helper for plugins [backend/plugin_sdk/contracts/tar_zst_extraction.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import io
import os
import sys
from functools import partial
from typing import TYPE_CHECKING

from core.archives.zstandard_reading import (
    TAR_ZST_SCRATCH_PREFIX,
    ArchiveCompressionError,
    ZstandardArchiveReader,
)
from core.concurrency.cancellation_cleanup import wait_for_task_completion
from core.concurrency.ephemeral_tasks import create_ephemeral_task
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exception_logging import log_handled_exception
from core.errors.exceptions import ValidationError
from core.errors.unexpected_exceptions import HANDLED_RUNTIME_EXCEPTIONS
from core.files.staged_transfer import STAGED_TRANSFER_CHUNK_SIZE
from core.files.temp_directory_scope import scoped_temp_directory
from core.filesystem.async_queries import async_makedirs
from core.filesystem.open_files import create_binary_owner_only, open_regular_binary_no_symlink
from core.hardware.reservation_exceptions import (
    DISK_RESERVATION_OPERATION_EXCEPTIONS,
    preserve_primary_exception_cleanup_failure,
)
from core.logging.trace import get_logger
from core.validation.requirements import require_non_negative_exact_int
from plugin_sdk.contracts.archive_extraction import (
    async_safe_tar_extractall,
    check_archive_shutdown,
)
from plugin_sdk.contracts.disk_claims import claim_plugin_reserved_write

if TYPE_CHECKING:
    from core.plugins.protocols_runtime import (
        PluginStorageReservationLeaseProtocol,
        PluginStorageRuntimeProtocol,
    )

__all__ = ("async_safe_tar_zst_extractall",)

LOGGER_NAME = "SoAI.plugin_sdk.contracts.tar_zst_extraction"
OPERATION = "plugin_sdk.tar_zst_extraction.decompress"
CLEANUP_OPERATION = "plugin_sdk.tar_zst_extraction.cleanup_temp"
CANCELLATION_COMPLETION_EXCEPTIONS: tuple[type[BaseException], ...] = (
    asyncio.CancelledError,
    *HANDLED_RUNTIME_EXCEPTIONS,
)


async def async_safe_tar_zst_extractall(
    archive_path: str,
    dest_dir: str,
    *,
    reservation_provider: PluginStorageRuntimeProtocol,
    temp_dir: str | None = None,
    max_decompressed_bytes: int | None = None,
    shutdown_event: asyncio.Event | None = None,
) -> None:
    if not archive_path.strip():
        raise ValidationError("archive_path must be provided.")
    if not dest_dir.strip():
        raise ValidationError("dest_dir must be provided.")
    if not os.path.exists(archive_path):
        raise ValidationError(f"Archive not found: {archive_path}")
    if max_decompressed_bytes is not None:
        require_non_negative_exact_int(
            max_decompressed_bytes,
            type_message="Archive expansion limit must be an integer.",
            range_message="Archive expansion limit must not be negative.",
        )
    event = shutdown_event if shutdown_event is not None else asyncio.Event()
    check_archive_shutdown(event)
    operation = create_ephemeral_task(
        _extract_from_scratch(
            archive_path,
            dest_dir,
            temp_dir=temp_dir if isinstance(temp_dir, str) and temp_dir.strip() else None,
            max_decompressed_bytes=max_decompressed_bytes,
            reservation_provider=reservation_provider,
            shutdown_event=event,
        ),
        name="plugin-zstd-extraction",
        log_exceptions=False,
    )
    try:
        await asyncio.shield(operation)
    except asyncio.CancelledError as cancellation:
        if not operation.done():
            event.set()
            await wait_for_task_completion(
                operation, retain_resources_until_complete=True, preserve_cancellation_requests=True
            )
        try:
            operation.result()
        except CANCELLATION_COMPLETION_EXCEPTIONS as operation_failure:
            if operation_failure is not cancellation:
                raise cancellation from operation_failure
        raise


async def _extract_from_scratch(
    archive_path: str,
    destination: str,
    *,
    temp_dir: str | None,
    max_decompressed_bytes: int | None,
    reservation_provider: PluginStorageRuntimeProtocol,
    shutdown_event: asyncio.Event,
) -> None:
    check_archive_shutdown(shutdown_event)
    if temp_dir is not None:
        await async_makedirs(temp_dir, exist_ok=True)
    held_reservations: list[PluginStorageReservationLeaseProtocol] = []
    extraction_committed = False
    try:
        async with scoped_temp_directory(
            directory=temp_dir, prefix=TAR_ZST_SCRATCH_PREFIX, operation_label="plugin-zstd"
        ) as scratch:
            temp_tar_path = os.path.join(scratch, "archive.tar")
            check_archive_shutdown(shutdown_event)
            await _decompress_to_temp_tar(
                archive_path=archive_path,
                temp_tar_path=temp_tar_path,
                max_decompressed_bytes=max_decompressed_bytes,
                reservation_provider=reservation_provider,
                held_reservations=held_reservations,
                shutdown_event=shutdown_event,
            )
            check_archive_shutdown(shutdown_event)
            await async_safe_tar_extractall(
                temp_tar_path,
                destination,
                reservation_provider=reservation_provider,
                shutdown_event=shutdown_event,
            )
            extraction_committed = True
    except OSError as cleanup_error:
        if not extraction_committed:
            raise
        log_handled_exception(
            get_logger(LOGGER_NAME),
            cleanup_error,
            message="Archive extraction committed but scratch directory cleanup failed.",
            operation=CLEANUP_OPERATION,
            level="warning",
        )
    finally:
        primary_exception = sys.exception()
        try:
            await _release_reservations(tuple(held_reservations))
        except DISK_RESERVATION_OPERATION_EXCEPTIONS as release_exception:
            preserve_primary_exception_cleanup_failure(
                primary_exception,
                release_exception,
                cleanup_action="Plugin tar.zst reservation release",
            )


async def _decompress_to_temp_tar(
    *,
    archive_path: str,
    temp_tar_path: str,
    max_decompressed_bytes: int | None,
    reservation_provider: PluginStorageRuntimeProtocol,
    held_reservations: list[PluginStorageReservationLeaseProtocol],
    shutdown_event: asyncio.Event,
) -> None:
    reserve = partial(
        reservation_provider.reserve_disk_space,
        path=temp_tar_path,
        operation=OPERATION,
        details={"archive_path": archive_path, "temp_tar_path": temp_tar_path},
    )
    declared_reservation: PluginStorageReservationLeaseProtocol | None = None
    if max_decompressed_bytes:
        declared_reservation = await reserve(required_bytes=max_decompressed_bytes)
        held_reservations.append(declared_reservation)
    check_archive_shutdown(shutdown_event)
    try:
        decompressed_bytes = 0
        with (
            open_regular_binary_no_symlink(os.path.realpath(archive_path)) as source_handle,
            ZstandardArchiveReader(source_handle) as reader,
            create_binary_owner_only(temp_tar_path) as dest_handle,
        ):
            while True:
                check_archive_shutdown(shutdown_event)
                chunk = await run_joined_thread_call(
                    reader.read,
                    STAGED_TRANSFER_CHUNK_SIZE,
                    task_name="plugin-zstd-read",
                    retain_resources_until_complete=True,
                )
                check_archive_shutdown(shutdown_event)
                if not chunk:
                    break
                decompressed_bytes += len(chunk)
                if (
                    max_decompressed_bytes is not None
                    and decompressed_bytes > max_decompressed_bytes
                ):
                    raise ValidationError(
                        "Decompressed tar.zst archive exceeds the configured limit.",
                    )
                reservation = declared_reservation
                if reservation is None:
                    reservation = await reserve(required_bytes=len(chunk))
                    held_reservations.append(reservation)
                check_archive_shutdown(shutdown_event)
                async with claim_plugin_reserved_write(
                    reservation,
                    size_bytes=len(chunk),
                    cleanup_action="Plugin SDK tar.zst claim settlement after write failure",
                ):
                    await run_joined_thread_call(
                        _write_and_flush,
                        dest_handle,
                        chunk,
                        task_name="plugin-zstd-write",
                        retain_resources_until_complete=True,
                    )
                if declared_reservation is None:
                    await reservation.release()
                    held_reservations.remove(reservation)
    except ArchiveCompressionError as compression_error:
        raise ValidationError(
            f"Invalid or incomplete Zstandard archive: {archive_path}",
            operation=OPERATION,
            cause=compression_error,
        ) from compression_error


def _write_and_flush(dest_handle: io.BufferedWriter, chunk: bytes) -> None:
    dest_handle.write(chunk)
    dest_handle.flush()


async def _release_reservations(
    reservations: tuple[PluginStorageReservationLeaseProtocol, ...],
) -> None:
    first_exception: Exception | None = None
    for reservation in reversed(reservations):
        try:
            await reservation.release()
        except DISK_RESERVATION_OPERATION_EXCEPTIONS as exception:
            if first_exception is None:
                first_exception = exception
            else:
                preserve_primary_exception_cleanup_failure(
                    first_exception,
                    exception,
                    cleanup_action="Plugin tar.zst reservation release",
                )
    if first_exception is not None:
        raise first_exception
