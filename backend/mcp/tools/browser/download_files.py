"""SoAI - Browser download file persistence [backend/mcp/tools/browser/download_files.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from typing import TYPE_CHECKING

from playwright.async_api import Error

from core.bootstrap.install_filesystem import unlink_if_exists
from core.concurrency.cancellation_cleanup import cancellation_cleanup
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.config.byte_sizes import MIB_BYTES
from core.errors.exceptions import ValidationError
from core.files.temp_files import create_secure_temp_file_descriptor
from core.filesystem.file_sync import flush_and_fsync_file
from core.filesystem.open_files import open_binary
from core.hardware.reservation_claims import claim_reserved_write
from core.hardware.reserved_writes import write_reserved_bytes

if TYPE_CHECKING:
    from playwright.async_api import Download

    from core.hardware.protocols_storage import StorageManagerProtocol

__all__ = ("save_browser_download_file",)

OPERATION_SAVE_BROWSER_DOWNLOAD = "mcp.browser.download.save_file"
_COPY_CHUNK_BYTES = MIB_BYTES


def _create_temp_path(downloads_dir: str) -> str:
    file_descriptor, temp_path = create_secure_temp_file_descriptor(
        directory=downloads_dir,
        prefix=".soai_browser_download_",
        suffix=".part",
    )
    os.close(file_descriptor)
    return temp_path


def _link_temp_to_target(temp_path: str, target_path: str) -> None:
    try:
        os.link(temp_path, target_path)
    except FileExistsError as exception:
        raise ValidationError("A browser download target file already exists.") from exception


def _copy_artifact_to_temp(
    storage_manager: StorageManagerProtocol,
    source_path: str,
    temp_path: str,
    target_path: str,
    download_url: str,
    expected_size_bytes: int | None,
) -> int:
    with open_binary(source_path, mode="rb") as source_file:
        source_size = os.fstat(source_file.fileno()).st_size
        with (
            storage_manager.reserve_disk_space(
                path=temp_path,
                required_bytes=source_size,
                operation=OPERATION_SAVE_BROWSER_DOWNLOAD,
                details={
                    "url": download_url,
                    "target_path": target_path,
                    "expected_size_bytes": expected_size_bytes,
                    "source_size_bytes": source_size,
                },
            ) as reservation,
            claim_reserved_write(reservation, size_bytes=source_size),
            open_binary(temp_path, mode="wb", buffering=0) as target_file,
        ):
            remaining = source_size
            while remaining:
                chunk = source_file.read(min(remaining, _COPY_CHUNK_BYTES))
                if not chunk:
                    break
                write_reserved_bytes(target_file, chunk, reservation=None)
                remaining -= len(chunk)
            if remaining or source_file.read(1):
                raise ValidationError("Browser download artifact size changed while saving.")
            flush_and_fsync_file(target_file)
    return source_size


async def save_browser_download_file(
    *,
    storage_manager: StorageManagerProtocol,
    download: Download,
    downloads_dir: str,
    target_path: str,
    download_url: str,
    expected_size_bytes: int | None,
) -> int:
    try:
        source_path = os.fspath(await download.path())
    except Error as exception:
        raise ValidationError(
            "The browser download has no accessible local artifact."
        ) from exception
    if not source_path:
        raise ValidationError("The browser download has no accessible local artifact.")
    temp_path: str | None = None

    def retain_cancelled_temp_path(path: str) -> None:
        nonlocal temp_path
        temp_path = path

    try:
        temp_path = await run_joined_thread_call(
            _create_temp_path,
            downloads_dir,
            task_name="browser-download-create-temp",
            cancelled_result_cleanup=retain_cancelled_temp_path,
            retain_resources_until_complete=True,
        )
        copied_bytes = await run_joined_thread_call(
            _copy_artifact_to_temp,
            storage_manager,
            source_path,
            temp_path,
            target_path,
            download_url,
            expected_size_bytes,
            task_name="browser-download-copy",
            retain_resources_until_complete=True,
        )
        await cancellation_cleanup(
            run_joined_thread_call(
                _link_temp_to_target,
                temp_path,
                target_path,
                task_name="browser-download-publish",
                retain_resources_until_complete=True,
            ),
            retain_resources_until_complete=True,
        )
        return copied_bytes
    finally:
        if temp_path is not None:
            await cancellation_cleanup(
                run_joined_thread_call(
                    unlink_if_exists,
                    temp_path,
                    task_name="browser-download-remove-staging-file",
                    retain_resources_until_complete=True,
                ),
                retain_resources_until_complete=True,
            )
