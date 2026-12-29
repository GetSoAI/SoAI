"""SoAI - Pinned Studio workspace capture and publication-root verification [backend/features/file_explorer/image_workspace_access.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from collections.abc import Callable
from functools import partial

from core.concurrency.bounded_blocking import BoundedBlockingPool
from core.concurrency.cancellation import check_cancellation_deadline
from core.concurrency.deadlines import MonotonicDeadline
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.concurrency.path_tree_lock import AsyncPathTreeLock
from core.concurrency.protocols import CancellationTokenProtocol
from core.files.anchored_directory import read_anchored_workspace_identity
from core.files.content_errors import FileContentChangedError
from core.files.protocols import FilesPathResolverProtocol
from core.files.protocols_explorer import FileSystemRootScopeProtocol
from core.studio.image_file_resources import ImagePreparedWorkspace
from core.studio.workspace_binding import ImageWorkspaceBinding
from core.types.json import JSONDict
from core.workspaces.user_workspace_path import (
    require_user_record_workspace_path,
    resolve_user_record_workspace_access,
)

__all__ = ("capture_image_workspace", "inspect_image_workspace", "prepare_image_workspace")


def inspect_image_workspace(
    scope: FileSystemRootScopeProtocol,
    reference: str,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
    expected: ImageWorkspaceBinding | None = None,
) -> ImageWorkspaceBinding:
    check_cancellation_deadline(
        cancellation.thread_event, deadline, operation="image_workspace.inspect"
    )
    if expected is not None and (
        expected.root_path != scope.root_path or expected.reference != reference
    ):
        raise FileContentChangedError("The accepted image workspace binding changed.")
    scope.validate(scope.root_path)
    identity = read_anchored_workspace_identity(
        scope.root_path, deadline=deadline, cancellation=cancellation
    )
    if expected is not None and not expected.identity.matches_file_object(identity):
        raise FileContentChangedError("The accepted image workspace root was replaced.")
    check_cancellation_deadline(
        cancellation.thread_event, deadline, operation="image_workspace.inspect"
    )
    return (
        expected
        if expected is not None
        else ImageWorkspaceBinding(reference, scope.root_path, identity)
    )


async def capture_image_workspace(
    scope: FileSystemRootScopeProtocol,
    reference: str,
    *,
    mutation_locks: AsyncPathTreeLock,
    pool: BoundedBlockingPool,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
    expected: ImageWorkspaceBinding | None = None,
) -> ImageWorkspaceBinding:
    def cancel_capture() -> None:
        cancellation.cancel("Image workspace inspection cancelled.")

    async with asyncio.timeout_at(deadline.deadline_monotonic):
        async with mutation_locks.lock_many([scope.root_path]):
            return await run_joined_thread_call(
                partial(
                    inspect_image_workspace, scope, reference, deadline, cancellation, expected
                ),
                task_name="image-workspace-inspection",
                pool=pool,
                admission_deadline=deadline,
                retain_resources_until_complete=True,
                on_cancel=cancel_capture,
            )


def _prepare_workspace(
    files: FilesPathResolverProtocol,
    create_scope: Callable[[str], FileSystemRootScopeProtocol],
    user: JSONDict,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
) -> ImagePreparedWorkspace:
    check_cancellation_deadline(
        cancellation.thread_event, deadline, operation="image_workspace.prepare"
    )
    reference = require_user_record_workspace_path(user)
    root_path = resolve_user_record_workspace_access(files, user)
    scope = create_scope(root_path)
    binding = inspect_image_workspace(scope, reference, deadline, cancellation)
    return ImagePreparedWorkspace(scope, binding)


async def prepare_image_workspace(
    files: FilesPathResolverProtocol,
    create_scope: Callable[[str], FileSystemRootScopeProtocol],
    mutation_locks: AsyncPathTreeLock,
    user: JSONDict,
    *,
    pool: BoundedBlockingPool,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
) -> ImagePreparedWorkspace:
    reference = require_user_record_workspace_path(user)
    root_path = files.resolve_path(reference)

    def cancel_preparation() -> None:
        cancellation.cancel("Image workspace preparation cancelled.")

    async with asyncio.timeout_at(deadline.deadline_monotonic):
        async with mutation_locks.lock_many((root_path,)):
            return await run_joined_thread_call(
                partial(_prepare_workspace, files, create_scope, user, deadline, cancellation),
                task_name="image-workspace-preparation",
                pool=pool,
                admission_deadline=deadline,
                retain_resources_until_complete=True,
                on_cancel=cancel_preparation,
            )
