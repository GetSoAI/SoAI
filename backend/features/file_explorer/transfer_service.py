"""SoAI - File explorer copy/move operations [backend/features/file_explorer/transfer_service.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import os
import stat
from functools import partial
from typing import TYPE_CHECKING

from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exceptions import ValidationError
from core.events.types_file_explorer import (
    FileExplorerOperation,
    FileSystemChangedEvent,
)
from core.files.directory_size import read_directory_size_bytes
from core.files.move_errors import DestinationExistsError
from core.files.path_policy import is_path_inside_directory, is_same_path
from core.files.protected_sqlite_runtime_paths import (
    ensure_directory_excludes_protected_sqlite_runtime_files,
    ensure_not_protected_sqlite_runtime_file,
)
from core.files.protected_subtrees import check_file_access
from features.file_explorer.event_publishing import try_publish_filesystem_event
from features.file_explorer.path_resolution import canonicalize_virtual_path
from features.file_explorer.secure_ops.secure_read_ops import verify_text_source

if TYPE_CHECKING:
    from core.concurrency.bounded_blocking import BoundedBlockingPool
    from core.concurrency.path_tree_lock import AsyncPathTreeLock
    from core.events.protocols import EventBusProtocol
    from core.files.protocols_explorer import FileSystemRootScopeProtocol
    from core.hardware.protocols_storage import StorageManagerProtocol
    from features.file_explorer.internal_protocols import SecureFileOpsProtocol

__all__ = (
    "copy_entry",
    "move_entry",
)


async def _resolve_transfer_paths(
    root_scope: FileSystemRootScopeProtocol,
    source_virtual_path: str,
    destination_virtual_path: str,
    pool: BoundedBlockingPool | None,
    operation: str,
) -> tuple[str, str]:
    source_real, destination_real = await run_joined_thread_call(
        lambda: (
            root_scope.resolve(source_virtual_path),
            root_scope.resolve(destination_virtual_path),
        ),
        pool=pool,
        task_name="file-explorer-transfer-paths",
    )
    if is_same_path(source_real, destination_real):
        raise ValidationError(
            "Source and destination paths are identical.",
            operation=operation,
        )
    return source_real, destination_real


async def move_entry(
    *,
    pool: BoundedBlockingPool | None = None,
    root_scope: FileSystemRootScopeProtocol,
    secure_ops: SecureFileOpsProtocol,
    mutation_locks: AsyncPathTreeLock,
    event_bus: EventBusProtocol,
    source_virtual_path: str,
    destination_virtual_path: str,
    overwrite: bool,
    database_path: str | None,
    expected_sha256: str | None = None,
    maximum_bytes: int = 0,
) -> None:
    source_virtual_path = canonicalize_virtual_path(root_scope, source_virtual_path)
    destination_virtual_path = canonicalize_virtual_path(root_scope, destination_virtual_path)
    source_real, destination_real = await _resolve_transfer_paths(
        root_scope, source_virtual_path, destination_virtual_path, pool, "file_explorer.move"
    )
    event: FileSystemChangedEvent | None = None
    async with mutation_locks.lock_many((source_real, destination_real)):
        for path in (source_real, destination_real):
            await check_file_access(
                path,
                root_scope.protected_paths,
                pool=pool,
                operation="file_explorer.move",
                include_descendants=True,
            )
        expected_identity = await verify_text_source(
            root_scope.root_path, source_real, expected_sha256, maximum_bytes, pool
        )
        st = await asyncio.to_thread(secure_ops.stat_path, source_real)
        is_dir = stat.S_ISDIR(st.st_mode)
        if is_dir:
            ensure_directory_excludes_protected_sqlite_runtime_files(
                source_real,
                database_path,
                operation="file_explorer.move",
            )
        else:
            ensure_not_protected_sqlite_runtime_file(
                source_real,
                database_path,
                operation="file_explorer.move",
            )
        ensure_not_protected_sqlite_runtime_file(
            destination_real,
            database_path,
            operation="file_explorer.move",
        )
        if await asyncio.to_thread(os.path.lexists, destination_real):
            if not overwrite:
                raise DestinationExistsError(
                    "Destination path already exists.",
                    operation="file_explorer.move",
                )
            if is_dir:
                raise ValidationError(
                    "Cannot overwrite an existing destination when moving a directory.",
                    operation="file_explorer.move",
                )
            if await asyncio.to_thread(os.path.isdir, destination_real):
                raise ValidationError(
                    "Destination path already exists and is a directory.",
                    operation="file_explorer.move",
                )
        if is_dir:
            if is_path_inside_directory(source_real, destination_real):
                raise ValidationError(
                    "Cannot move a directory into itself.",
                    operation="file_explorer.move",
                )
        await run_joined_thread_call(
            partial(
                secure_ops.move_entry,
                source_real,
                destination_real,
                root_path=root_scope.root_path,
                **(
                    {"expected_identity": expected_identity}
                    if expected_identity is not None
                    else {}
                ),
                overwrite=overwrite,
            ),
            pool=pool,
            task_name="file-explorer-move",
            retain_resources_until_complete=True,
        )
        event = FileSystemChangedEvent(
            operation=FileExplorerOperation.MOVE,
            virtual_path=source_virtual_path,
            is_directory=is_dir,
            destination_virtual_path=destination_virtual_path,
            workspace_root_path=root_scope.root_path,
        )
    if event is not None:
        await try_publish_filesystem_event(event_bus, event)


async def copy_entry(
    *,
    root_scope: FileSystemRootScopeProtocol,
    secure_ops: SecureFileOpsProtocol,
    mutation_locks: AsyncPathTreeLock,
    event_bus: EventBusProtocol,
    storage_manager: StorageManagerProtocol,
    directory_search_pool: BoundedBlockingPool,
    source_virtual_path: str,
    destination_virtual_path: str,
    overwrite: bool,
    database_path: str | None,
) -> None:
    source_virtual_path = canonicalize_virtual_path(root_scope, source_virtual_path)
    destination_virtual_path = canonicalize_virtual_path(root_scope, destination_virtual_path)
    source_real, destination_real = await _resolve_transfer_paths(
        root_scope,
        source_virtual_path,
        destination_virtual_path,
        directory_search_pool,
        "file_explorer.copy",
    )
    event: FileSystemChangedEvent | None = None
    async with mutation_locks.lock_many((source_real, destination_real)):
        for path in (source_real, destination_real):
            await check_file_access(
                path,
                root_scope.protected_paths,
                pool=directory_search_pool,
                operation="file_explorer.copy",
                include_descendants=True,
            )
        st = await asyncio.to_thread(secure_ops.stat_path, source_real)
        is_dir = stat.S_ISDIR(st.st_mode)
        ensure_not_protected_sqlite_runtime_file(
            destination_real,
            database_path,
            operation="file_explorer.copy",
        )
        if os.path.lexists(destination_real):
            if not overwrite:
                raise DestinationExistsError(
                    "Destination path already exists.",
                    operation="file_explorer.copy",
                )
            if is_dir:
                raise ValidationError(
                    "Cannot overwrite an existing destination when copying a directory.",
                    operation="file_explorer.copy",
                )
            if os.path.isdir(destination_real):
                raise ValidationError(
                    "Destination path already exists and is a directory.",
                    operation="file_explorer.copy",
                )
        if is_dir:
            if is_path_inside_directory(source_real, destination_real):
                raise ValidationError(
                    "Cannot copy a directory into itself.",
                    operation="file_explorer.copy",
                )
            required_bytes = await read_directory_size_bytes(
                root_scope.root_path, source_real, directory_search_pool
            )
            with storage_manager.reserve_disk_space(
                path=os.path.dirname(destination_real),
                required_bytes=required_bytes,
                operation="file_explorer.copy_entry",
                details={
                    "source_path": source_real,
                    "destination_path": destination_real,
                    "is_directory": True,
                    "required_bytes": required_bytes,
                },
            ) as reservation:
                await run_joined_thread_call(
                    partial(
                        secure_ops.copy_directory,
                        source_real,
                        destination_real,
                        root_path=root_scope.root_path,
                        write_reservation=reservation,
                    ),
                    task_name="file-explorer-copy-directory",
                    retain_resources_until_complete=True,
                )
        else:
            required_bytes = int(st.st_size)
            with storage_manager.reserve_disk_space(
                path=os.path.dirname(destination_real),
                required_bytes=required_bytes,
                operation="file_explorer.copy_entry",
                details={
                    "source_path": source_real,
                    "destination_path": destination_real,
                    "is_directory": False,
                    "required_bytes": required_bytes,
                },
            ) as reservation:
                await run_joined_thread_call(
                    partial(
                        secure_ops.copy_file,
                        source_real,
                        destination_real,
                        root_path=root_scope.root_path,
                        write_reservation=reservation,
                        overwrite=overwrite,
                    ),
                    task_name="file-explorer-copy-file",
                    retain_resources_until_complete=True,
                )
        event = FileSystemChangedEvent(
            operation=FileExplorerOperation.COPY,
            virtual_path=source_virtual_path,
            is_directory=is_dir,
            destination_virtual_path=destination_virtual_path,
            workspace_root_path=root_scope.root_path,
        )
    if event is not None:
        await try_publish_filesystem_event(event_bus, event)
