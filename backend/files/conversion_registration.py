"""SoAI - Register verified workspace and Studio copies in managed file storage [backend/files/conversion_registration.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import os
from typing import TYPE_CHECKING

from core.concurrency.cancellation_cleanup import run_idempotent_current_task_operation
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.config.upload_limits import UploadLimitType, resolve_upload_limit_bytes
from core.errors.exceptions import ValidationError
from core.errors.unexpected_exceptions import TERMINAL_RUNTIME_EXCEPTIONS
from core.files.anchored_directory import require_anchored_directory_identity
from core.files.commit_receipt import FilePublicationUncertainError
from core.files.conversion_source import capture_conversion_source
from core.files.descriptor_reading import read_descriptor_at
from core.files.operations import secure_filename
from core.files.protected_subtrees import require_unprotected_file_path
from core.files.staged_transfer import stage_chunks_to_temp_file
from core.files.storage_root_resolution import resolve_managed_files_storage_root
from core.files.upload_validation import validate_upload_file_type
from core.hardware.reservation_claims import claim_reserved_write
from core.studio.artifact_refresh import StudioArtifactSnapshot
from core.workspaces.user_workspace_path import user_workspace_gate
from files.conversion_task import begin_conversion_publication
from files.handlers.upload import publish_upload
from files.upload_acceptance import UploadAcceptance

if TYPE_CHECKING:
    from core.concurrency.deadlines import MonotonicDeadline
    from core.concurrency.protocols import CancellationTokenProtocol
    from core.files.file_identity import FileIdentity
    from core.files.protocols_explorer import FileSystemRootScopeProtocol
    from core.files.staged_transfer import StagedTransferResult
    from core.types.json import JSONDict
    from files.conversion_input import OpenedConversionInput
    from files.dependencies import FileConversionServiceDependencies

__all__ = ("register_file", "registration_result")


_REGISTRATION_FAILURES: tuple[type[BaseException], ...] = (
    asyncio.CancelledError,
    *TERMINAL_RUNTIME_EXCEPTIONS,
)


def registration_result(file_id: str, filename: str) -> JSONDict:
    return {"status": "completed", "file_id": file_id, "filename": filename}


async def register_file(
    deps: FileConversionServiceDependencies,
    source: OpenedConversionInput | StudioArtifactSnapshot,
    scope: FileSystemRootScopeProtocol,
    identity: FileIdentity,
    revision: int,
    user_id: int,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
    job_directory: str,
    file_id: str,
) -> JSONDict:
    inputs = deps.inputs
    storage = deps.documents.staging.storage
    filename = secure_filename(
        source.download_filename if isinstance(source, StudioArtifactSnapshot) else source.name
    )
    maximum_bytes = resolve_upload_limit_bytes(inputs.config, UploadLimitType.FILE)

    def capture() -> tuple[str, StagedTransferResult]:
        root = resolve_managed_files_storage_root(inputs.config, inputs.paths)
        require_unprotected_file_path(
            root, scope.protected_paths, operation="files.upload_destination"
        )
        if isinstance(source, StudioArtifactSnapshot):
            validate_upload_file_type(
                content_type=source.content_type,
                file_content_sample=source.image_bytes[:8192],
                purpose="assistants",
                filename=filename,
            )
            with storage.reserve_disk_space(
                path=job_directory,
                required_bytes=len(source.image_bytes),
                operation="files.register",
            ) as reservation:
                staged = stage_chunks_to_temp_file(
                    (source.image_bytes,),
                    temp_dir=job_directory,
                    suffix=".upload",
                    max_bytes=maximum_bytes,
                    expected_sha256=source.sha256,
                    on_chunk_write_scope=lambda byte_count: claim_reserved_write(
                        reservation, size_bytes=byte_count
                    ),
                )
        else:
            descriptor = source.media.descriptor
            if os.fstat(descriptor).st_nlink != 1:
                raise ValidationError("Select a regular file without additional hard links.")
            validate_upload_file_type(
                content_type=None,
                file_content_sample=read_descriptor_at(descriptor, 8192, 0),
                purpose="assistants",
                filename=filename,
            )
            staged = capture_conversion_source(
                descriptor,
                job_directory,
                suffix=".upload",
                maximum_bytes=maximum_bytes,
                storage=storage,
                cancellation=cancellation,
                deadline=deadline,
                operation="files.register",
                allow_empty=False,
            ).content
        require_anchored_directory_identity(
            scope.root_path,
            (identity.device, identity.inode),
            deadline=deadline,
            cancellation=cancellation,
        )
        return root, staged

    root, staged = await run_joined_thread_call(
        capture,
        pool=inputs.pool,
        task_name="registration-snapshot",
        admission_deadline=deadline,
        retain_resources_until_complete=True,
    )
    acceptance = UploadAcceptance(
        database_files=inputs.database,
        database_operation_status=deps.database_operation_status,
        temporary_path=staged.file_path,
        user_id=user_id,
        api_key_id=None,
        file_id=file_id,
    )
    async with user_workspace_gate(deps.workspace_locks, user_id, deadline):
        await inputs.require_workspace(
            scope.root_path, user_id, deadline, expected_revision=revision
        )
        if not isinstance(source, StudioArtifactSnapshot):
            await source.media.verify(deadline)
        await begin_conversion_publication(deps.registry, os.path.basename(job_directory))
        cancellation.raise_if_cancelled()
        try:
            await publish_upload(
                acceptance,
                storage,
                cancellation,
                storage_root=root,
                safe_filename=filename,
                temp_file_size=staged.size_bytes,
                purpose="assistants",
                content_sha256=staged.sha256_hex,
            )
        except _REGISTRATION_FAILURES:
            failure = await run_idempotent_current_task_operation(
                acceptance.cleanup, restore_cancellation_requests=False
            )
            if failure is not None:
                raise FilePublicationUncertainError(
                    "Registration needs reconciliation."
                ) from failure
            if not acceptance.record_accepted:
                raise
    return registration_result(file_id, filename)
