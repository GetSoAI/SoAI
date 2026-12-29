"""SoAI - Owned input receipt release and per-role cleanup facts [backend/features/file_explorer/image_input_release.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import replace

from core.concurrency.bounded_blocking import BoundedBlockingPool
from core.concurrency.cancellation import CancellationToken
from core.concurrency.deadlines import MonotonicDeadline, deadline_after
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.concurrency.path_tree_lock import AsyncPathTreeLock
from core.concurrency.protocols import CancellationTokenProtocol
from core.errors.exceptions import SoAIError
from core.files.commit_receipt import FileCleanupIncompleteError, FileCommitReceipt
from core.files.file_identity import FileIdentity
from core.studio.image_cleanup import ImageInputReleaseResult
from core.studio.image_storage_paths import ImageStoragePaths
from core.studio.input_assets import ImageTaskAssets
from core.timing.constants import LOCAL_IO_TIMEOUT_SEC
from features.file_explorer.image_private_release import (
    discard_private_image_files,
    release_private_image_content,
)

__all__ = (
    "discard_prepared_image_copies",
    "release_image_execution_copies",
    "release_image_inputs",
)


async def release_image_inputs(
    assets: ImageTaskAssets,
    *,
    paths: ImageStoragePaths,
    locks: AsyncPathTreeLock,
    pool: BoundedBlockingPool,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
    retain_originals: frozenset[int] = frozenset(),
) -> ImageInputReleaseResult:
    content = tuple(
        (index, is_copy, receipt)
        for index, snapshot in enumerate(assets.inputs)
        for is_copy, receipt in ((False, snapshot.original), (True, snapshot.execution_copy))
        if receipt is not None and (is_copy or index not in retain_originals)
    )
    released = frozenset(
        position
        for position, (index, is_copy, _) in enumerate(content)
        if index in (assets.released_execution_copies if is_copy else assets.released_originals)
    )
    result = await release_private_image_content(
        tuple(receipt for _, _, receipt in content),
        released,
        paths=paths,
        locks=locks,
        pool=pool,
        deadline=deadline,
        cancellation=cancellation,
        retained_roots=frozenset(
            assets.inputs[index].original.root_path for index in retain_originals
        ),
    )
    settled = replace(
        assets,
        released_originals=frozenset(
            index
            for position, (index, is_copy, _) in enumerate(content)
            if not is_copy and position in result.released
        ),
        released_execution_copies=frozenset(
            index
            for position, (index, is_copy, _) in enumerate(content)
            if is_copy and position in result.released
        ),
    )
    return ImageInputReleaseResult(settled, result.complete, result.failure)


async def release_image_execution_copies(
    assets: ImageTaskAssets,
    *,
    paths: ImageStoragePaths,
    locks: AsyncPathTreeLock,
    pool: BoundedBlockingPool,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
) -> ImageInputReleaseResult:
    copies = tuple(
        (index, snapshot.execution_copy)
        for index, snapshot in enumerate(assets.inputs)
        if snapshot.execution_copy is not None
    )
    result = await release_private_image_content(
        tuple(receipt for _, receipt in copies),
        frozenset(
            position
            for position, (index, _) in enumerate(copies)
            if index in assets.released_execution_copies
        ),
        paths=paths,
        locks=locks,
        pool=pool,
        deadline=deadline,
        cancellation=cancellation,
        retain_directories=True,
    )
    settled = replace(
        assets,
        released_execution_copies=frozenset(
            index for position, (index, _) in enumerate(copies) if position in result.released
        ),
    )
    return ImageInputReleaseResult(settled, result.complete, result.failure)


async def discard_prepared_image_copies(
    receipts: tuple[FileCommitReceipt, ...],
    *,
    directory: str,
    directory_identity: tuple[int, int],
    pending: dict[str, FileIdentity],
    locks: AsyncPathTreeLock,
    locations: tuple[str, ...],
    pool: BoundedBlockingPool,
    cancellation_id: str,
) -> None:
    if not receipts and not pending:
        return
    deadline = deadline_after(LOCAL_IO_TIMEOUT_SEC)
    try:
        async with locks.lock_many_before(locations, deadline):
            await run_joined_thread_call(
                discard_private_image_files,
                receipts,
                deadline,
                CancellationToken(cancellation_id, owner="image-preparation-rollback"),
                directory,
                directory_identity,
                pending,
                task_name="image-preparation-rollback",
                pool=pool,
                admission_deadline=deadline,
                retain_resources_until_complete=True,
            )
    except (SoAIError, OSError) as cleanup_error:
        raise FileCleanupIncompleteError(
            "Rejected image preparation copies could not be fully reclaimed.",
            cause=cleanup_error,
        ) from cleanup_error
