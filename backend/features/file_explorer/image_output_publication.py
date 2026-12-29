"""SoAI - Accepted workspace publication of owned image bytes [backend/features/file_explorer/image_output_publication.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Awaitable

from core.concurrency.context import create_system_cancellation_id
from core.concurrency.deadlines import MonotonicDeadline
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.concurrency.protocols import CancellationTokenProtocol
from core.errors.exceptions import SoAITimeoutError, ValidationError
from core.files.commit_preconditions import FileCommitPreconditions, FilePublicationRecovery
from core.files.commit_receipt import FileCommitReceipt, FilePublicationUncertainError
from core.files.content_errors import FileContentChangedError
from core.files.move_errors import DestinationExistsError
from core.files.move_with_cancellation import MoveFileCommittedAfterCancellationError
from core.files.protocols_explorer import FileExplorerCoreProtocol
from core.filesystem.operation_errors import build_filesystem_operation_error
from core.logging.trace import get_logger
from core.studio.artifact_refresh import build_studio_verification_timeout
from core.studio.image_artifacts import ImageProducedArtifact, ImagePublicationState
from core.studio.image_file_resources import ImageFileOperationResources
from core.studio.image_publication import image_output_relative_path
from core.studio.workspace_binding import ImageWorkspaceBinding
from core.tasks.asyncio_task_spawner import spawn_tracked_task

__all__ = ("start_owned_image_publication",)

LOGGER_NAME = "SoAI.features.file_explorer.image_output_publication"


def start_owned_image_publication(
    task_id: str,
    workspace: ImageWorkspaceBinding,
    output: ImageProducedArtifact,
    *,
    files: FileExplorerCoreProtocol,
    resources: ImageFileOperationResources,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
    recovery: FilePublicationRecovery = FilePublicationRecovery.NEW,
    recovery_deadline: MonotonicDeadline | None = None,
    owner_observes_result: bool = False,
) -> Awaitable[FileCommitReceipt]:
    def cancel_publication() -> None:
        cancellation.cancel("Image publication cancelled.")

    async def publish() -> FileCommitReceipt:
        if output.publication is not ImagePublicationState.UNCERTAIN:
            raise ValidationError("Image publication requires its authorized output intent.")
        scope = await run_joined_thread_call(
            files.create_workspace_scope,
            workspace.root_path,
            task_name="image-publication-workspace",
            pool=resources.pool,
            admission_deadline=recovery_deadline or deadline,
            retain_resources_until_complete=True,
            on_cancel=cancel_publication,
        )
        if scope.root_path != workspace.root_path:
            raise FileContentChangedError("The accepted image publication workspace changed.")
        destination = f"/{image_output_relative_path(task_id, output)}"
        try:
            return await files.move_staged_upload(
                root_scope=scope,
                temp_path=output.staged.destination_path,
                expected_size=output.staged.file_identity.size,
                expected_sha256=output.staged.sha256_hex,
                file_content_pool=resources.pool,
                virtual_destination=destination,
                token=cancellation,
                create_missing_parents=recovery is not FilePublicationRecovery.VERIFY,
                preconditions=FileCommitPreconditions(
                    output.staged,
                    workspace.identity,
                    deadline,
                    recovery,
                    recovery_deadline,
                ),
            )
        except (FileNotFoundError, DestinationExistsError) as exception:
            if recovery is FilePublicationRecovery.NEW:
                raise
            raise FilePublicationUncertainError(
                "Image publication lacks an intact stage or a verified destination."
            ) from exception

    async def settle() -> FileCommitReceipt:
        try:
            return await publish()
        except MoveFileCommittedAfterCancellationError as exception:
            if exception.receipt is None:
                raise
            return exception.receipt
        except TimeoutError as exception:
            if recovery is FilePublicationRecovery.VERIFY:
                raise build_studio_verification_timeout() from exception
            failure = SoAITimeoutError("Image publication exceeded its deadline.", cause=exception)
            failure.public_message = (
                "The image could not be saved before its deadline. "
                "Check the task's saved outputs before submitting again."
            )
            raise failure from exception
        except OSError as exception:
            raise build_filesystem_operation_error(exception) from exception

    if recovery is FilePublicationRecovery.VERIFY:
        return settle()
    return spawn_tracked_task(
        settle(),
        name="owned-image-output-publication",
        logger=get_logger(LOGGER_NAME),
        cancellation_binder=resources.cancellation_binder,
        cancellation_id=create_system_cancellation_id("owned-image-output-publication"),
        owner="owned-image-output-publication",
        finalizer_tracker=resources.finalizers,
        owner_observes_result=owner_observes_result,
    )
