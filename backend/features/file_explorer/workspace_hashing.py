"""SoAI - Workspace file digest reads [backend/features/file_explorer/workspace_hashing.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from functools import partial

from core.concurrency.bounded_blocking import BoundedBlockingPool
from core.concurrency.cancellation import CancellationToken
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exceptions import NotFoundError
from core.files.content_errors import FileContentChangedError, FileContentLimitExceededError
from core.files.content_hashing import hash_descriptor_content
from core.files.file_identity import FileIdentity
from core.files.managed_file_opening import open_managed_file_descriptor
from core.files.managed_storage_errors import FileInUseError, FileStorageSecurityError
from core.files.managed_storage_traversal import close_file_descriptor_stack
from core.files.protocols_explorer import FileSystemRootScopeProtocol
from core.filesystem.windows_sharing_conflicts import is_windows_sharing_conflict

__all__ = ("read_workspace_hash",)


def _hash_workspace_file(
    root_scope: FileSystemRootScopeProtocol,
    real_path: str,
    cancellation: CancellationToken,
    expected_stat: os.stat_result | None,
) -> str:
    root_scope.validate(real_path)
    cancellation.raise_if_cancelled()
    try:
        opened = open_managed_file_descriptor(root_scope.root_path, real_path)
    except FileStorageSecurityError as exception:
        cause = exception.__cause__
        if isinstance(cause, FileNotFoundError | NotADirectoryError):
            raise NotFoundError("The workspace file is no longer available.") from exception
        if cause is not None and is_windows_sharing_conflict(cause):
            raise FileInUseError("The workspace file is open for writing.") from exception
        raise
    except (FileNotFoundError, NotADirectoryError) as exception:
        raise NotFoundError("The workspace file is no longer available.") from exception
    descriptor = opened.descriptor
    try:
        before = FileIdentity.from_stat(os.fstat(descriptor))
        if expected_stat is not None and not FileIdentity.from_stat(
            expected_stat
        ).matches_path_snapshot(before):
            raise FileContentChangedError("The file changed before its checksum was read.")
        try:
            digest = hash_descriptor_content(
                descriptor,
                maximum_bytes=before.size,
                check_cancellation=cancellation.raise_if_cancelled,
            )
        except FileContentLimitExceededError as exception:
            raise FileContentChangedError(
                "The file grew while its checksum was read."
            ) from exception
        after = FileIdentity.from_stat(os.fstat(descriptor))
        if digest.size_bytes != before.size or not before.matches_descriptor_snapshot(after):
            raise FileContentChangedError("The file changed while its checksum was read.")
        return digest.sha256_hex
    finally:
        close_file_descriptor_stack([descriptor])


async def read_workspace_hash(
    root_scope: FileSystemRootScopeProtocol,
    real_path: str,
    pool: BoundedBlockingPool,
    *,
    expected_stat: os.stat_result | None = None,
) -> str:
    cancellation = CancellationToken("file-explorer-hash")

    def cancel_read() -> None:
        cancellation.cancel("Workspace checksum read cancelled.")

    return await run_joined_thread_call(
        partial(_hash_workspace_file, root_scope, real_path, cancellation, expected_stat),
        task_name="file-explorer-hash",
        pool=pool,
        on_cancel=cancel_read,
        retain_resources_until_complete=True,
    )
