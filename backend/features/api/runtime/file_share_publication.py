"""SoAI - Verified durable file-share publication [backend/features/api/runtime/file_share_publication.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from functools import partial
from typing import TYPE_CHECKING

from core.concurrency.deadlines import deadline_after
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exceptions import ValidationError
from core.files.anchored_directory import require_anchored_directory_identity
from core.files.commit_preconditions import FileCommitPreconditions
from core.files.commit_receipt import FileCommitReceipt
from core.files.content_snapshot import capture_file_snapshot
from core.files.content_verification import require_descriptor_content
from core.files.file_identity import FileIdentity
from core.files.move_errors import DestinationExistsError
from core.files.operations import secure_filename
from core.files.temp_directory_scope import scoped_temp_directory
from core.files.upload_size_validation import ensure_upload_size_within_limit
from core.files.workspace_descriptor import open_workspace_file_descriptor
from core.hardware.reservation_claims import claim_reserved_write
from core.timing.constants import INTERACTIVE_TIMEOUT_SEC

if TYPE_CHECKING:
    from core.concurrency.deadlines import MonotonicDeadline
    from core.concurrency.protocols import CancellationTokenProtocol
    from core.files.protocols_explorer import FileSystemRootScopeProtocol
    from features.api.runtime.context import ApiContext

__all__ = ("publish_shared_descriptor",)


def _capture_shared_source(
    api_context: ApiContext,
    descriptor: int,
    directory: str,
    maximum_bytes: int,
    cancellation: CancellationTokenProtocol,
    deadline: MonotonicDeadline,
) -> FileCommitReceipt:
    size = os.fstat(descriptor).st_size
    ensure_upload_size_within_limit(size, maximum_bytes=maximum_bytes)
    with api_context.dependencies.storage_manager.reserve_disk_space(
        path=directory,
        required_bytes=max(1, size),
        operation="file_share.stage",
        details={"purpose": "file_share"},
    ) as reservation:
        snapshot = capture_file_snapshot(
            descriptor=descriptor,
            directory=directory,
            suffix="",
            maximum_bytes=maximum_bytes,
            cancellation=cancellation,
            deadline=deadline,
            on_chunk_write_scope=lambda size_bytes: claim_reserved_write(
                reservation, size_bytes=size_bytes
            ),
        )
    return FileCommitReceipt(
        root_path=directory,
        relative_path=os.path.basename(snapshot.content.file_path),
        root_identity=(os.stat(directory).st_dev, os.stat(directory).st_ino),
        file_identity=FileIdentity.from_stat(os.stat(snapshot.content.file_path)),
        sha256_hex=snapshot.content.sha256_hex,
    )


def _matches_shared_destination(
    root: str,
    root_identity: FileIdentity,
    destination: str,
    receipt: FileCommitReceipt,
    cancellation: CancellationTokenProtocol,
    deadline: MonotonicDeadline,
) -> bool:
    expected_root_identity = (root_identity.device, root_identity.inode)
    require_anchored_directory_identity(root, expected_root_identity)
    try:
        opened = open_workspace_file_descriptor(root, destination, error_cls=ValidationError)
    except ValidationError as exception:
        if isinstance(exception.__cause__, FileNotFoundError):
            return False
        raise
    try:
        require_descriptor_content(
            opened.descriptor,
            expected_size=receipt.file_identity.size,
            expected_sha256=receipt.sha256_hex,
            cancellation=cancellation,
            deadline=deadline,
        )
    finally:
        os.close(opened.descriptor)
    require_anchored_directory_identity(root, expected_root_identity)
    return True


async def publish_shared_descriptor(
    *,
    api_context: ApiContext,
    root_scope: FileSystemRootScopeProtocol,
    descriptor: int,
    filename: str,
    maximum_bytes: int,
    cancellation: CancellationTokenProtocol,
) -> str:
    files = api_context.dependencies.file_explorer_core
    if files is None:
        raise ValidationError("File explorer service is unavailable.")
    safe_filename = secure_filename(filename)
    if not safe_filename:
        raise ValidationError("The shared file name is invalid.")
    deadline = deadline_after(INTERACTIVE_TIMEOUT_SEC)
    pool = api_context.dependencies.file_content_pool

    def cancel_capture() -> None:
        cancellation.cancel("File sharing cancelled.")

    destination_identity = await run_joined_thread_call(
        lambda: FileIdentity.from_stat(os.stat(root_scope.root_path)),
        task_name="file-share-root",
        pool=pool,
        admission_deadline=deadline,
    )
    async with scoped_temp_directory(
        directory=None, prefix=".soai-file-share-", operation_label="file-share"
    ) as directory:
        receipt = await run_joined_thread_call(
            _capture_shared_source,
            api_context,
            descriptor,
            directory,
            maximum_bytes,
            cancellation,
            deadline,
            task_name="file-share-capture",
            pool=pool,
            admission_deadline=deadline,
            retain_resources_until_complete=True,
            on_cancel=cancel_capture,
        )
        destination = f"/SoAI Shared/{receipt.sha256_hex}/{safe_filename}"
        matches = partial(
            _matches_shared_destination,
            root_scope.root_path,
            destination_identity,
            destination,
            receipt,
            cancellation,
            deadline,
        )
        if await run_joined_thread_call(
            matches,
            task_name="file-share-existing",
            pool=pool,
            admission_deadline=deadline,
            retain_resources_until_complete=True,
        ):
            return destination
        try:
            await files.move_staged_upload(
                root_scope=root_scope,
                temp_path=receipt.destination_path,
                expected_size=receipt.file_identity.size,
                expected_sha256=receipt.sha256_hex,
                file_content_pool=pool,
                virtual_destination=destination,
                token=cancellation,
                create_missing_parents=True,
                preconditions=FileCommitPreconditions(receipt, destination_identity, deadline),
            )
        except DestinationExistsError:
            if not await run_joined_thread_call(
                matches,
                task_name="file-share-concurrent",
                pool=pool,
                admission_deadline=deadline,
                retain_resources_until_complete=True,
            ):
                raise
        await files.notify_upload_complete(root_scope, destination)
        return destination
