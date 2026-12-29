"""SoAI - Studio saved-output authorization and conclusive observations [backend/features/studio/artifact_authority.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from collections.abc import Coroutine

from core.concurrency.cancellation import CancellationToken, TaskCancelledError
from core.concurrency.cancellation_cleanup import wait_for_task_completion
from core.concurrency.context import create_system_cancellation_id
from core.concurrency.deadlines import MonotonicDeadline
from core.errors.exception_coercion import coerce_to_soai_error
from core.errors.exception_logging import log_exception
from core.errors.exceptions import (
    PayloadTooLargeError,
    SoAIError,
    SoAITimeoutError,
)
from core.errors.payload import ErrorPublicPayload
from core.errors.public_projection import project_public_error
from core.files.commit_receipt import FilePublicationUncertainError
from core.logging.trace import get_logger
from core.studio.artifact_refresh import (
    StudioArtifactObservation,
    StudioOutputRefresh,
    StudioOutputRefreshOutcome,
    StudioSavedOutput,
    classify_receipt_observation,
    missing_artifact,
    missing_comparison_source,
    studio_artifact_record_changed,
    studio_artifact_workspace_changed,
)
from core.studio.image_artifacts import (
    ImageArtifactAvailability,
    ImagePublicationState,
)
from core.studio.image_terminal_result import ImageTerminalResult
from core.studio.workspace_binding import ImageWorkspaceBinding
from core.tasks.asyncio_task_spawner import spawn_tracked_task
from core.tasks.task import Task
from core.timing.epoch import epoch_ms
from core.types.json import JSONDict
from core.validation.integers import is_strict_int
from features.studio.artifact_observation import commit_studio_artifact_observations
from features.studio.dependencies import StudioArtifactServiceDependencies

__all__ = ("StudioArtifactAuthority",)

LOGGER_NAME = "SoAI.features.studio.artifact_authority"
OPERATION_STUDIO_ARTIFACT_CANCELLED_SETTLEMENT = "studio.artifact.cancelled_settlement"


class StudioArtifactAuthority:
    def __init__(self, deps: StudioArtifactServiceDependencies) -> None:
        self._deps = deps

    async def run_owned[T](
        self,
        operation: Coroutine[None, None, T],
        cancellation: CancellationToken,
        *,
        name: str,
        details: JSONDict,
    ) -> T:
        owner = spawn_tracked_task(
            operation,
            name=name,
            cancellation_binder=self._deps.cancellation_binder,
            cancellation_id=create_system_cancellation_id(name),
            owner=name,
            finalizer_tracker=self._deps.finalizers,
            owner_observes_result=True,
        )
        try:
            return await asyncio.shield(owner)
        except TimeoutError as exception:
            timeout = SoAITimeoutError(
                "Studio artifact access exceeded its deadline.", cause=exception
            )
            timeout.public_message = "Accessing the saved image took too long. Retry the operation."
            raise timeout from exception
        except asyncio.CancelledError:
            cancellation.cancel("Image artifact operation cancelled.")
            await wait_for_task_completion(owner, retain_resources_until_complete=True)
            failure = owner.exception() if not owner.cancelled() else None
            if isinstance(failure, Exception) and not isinstance(failure, TaskCancelledError):
                log_exception(
                    get_logger(LOGGER_NAME),
                    coerce_to_soai_error(
                        failure, operation=OPERATION_STUDIO_ARTIFACT_CANCELLED_SETTLEMENT
                    ),
                    message="Image artifact verification settled with a failure after its observer cancelled.",
                    operation=OPERATION_STUDIO_ARTIFACT_CANCELLED_SETTLEMENT,
                    details=details,
                    level="warning",
                )
            raise

    async def reconcile_terminal_publications(
        self, task: Task, cancellation: CancellationToken, *, indices: set[int] | None = None
    ) -> dict[int, StudioOutputRefresh]:
        if not task.status.is_terminal():
            return {}
        terminal = ImageTerminalResult.from_dict(task.result)
        execution = terminal.execution
        reconciling = {
            execution.global_output_index(output.index)
            for output in execution.produced_artifacts
            if output.publication is ImagePublicationState.UNCERTAIN
        }
        if indices is not None:
            reconciling.intersection_update(indices)
        if not reconciling:
            return {}
        await self._deps.settle_private_resources(task)
        cancellation.raise_if_cancelled()
        reconciled = await self._deps.registry.get(task.task_id, force_refresh=True)
        if reconciled is None or reconciled.user_id != task.user_id:
            raise missing_artifact()
        return _publication_refreshes(ImageTerminalResult.from_dict(reconciled.result), reconciling)

    async def read_original(
        self,
        task_id: str,
        index: int,
        user_id: int,
        cancellation: CancellationToken,
        deadline: MonotonicDeadline,
    ) -> tuple[bytes, str]:
        database = self._deps.database
        async with asyncio.timeout_at(deadline.deadline_monotonic):
            cancellation.raise_if_cancelled()
            source = await database.read_owned_studio_original(user_id, task_id, index)
            await self.require_current_workspace(
                source.account, source.workspace, deadline, cancellation
            )
            image_bytes = await self._deps.read_receipt(
                source.original.original,
                resources=self._deps.file_resources,
                maximum_bytes=source.maximum_bytes,
                deadline=deadline,
                cancellation=cancellation,
                allow_matching_content=True,
                owner_observes_result=True,
            )
            current = await database.read_owned_studio_original(user_id, task_id, index)
            await self.require_current_workspace(
                current.account, current.workspace, deadline, cancellation
            )
            if current != source:
                raise missing_comparison_source()
            return image_bytes, source.original.content_type

    async def require_current_workspace(
        self,
        account: JSONDict,
        workspace: ImageWorkspaceBinding,
        deadline: MonotonicDeadline,
        cancellation: CancellationToken,
    ) -> None:
        current = await self._deps.workspace(
            account, pool=self._deps.pool, deadline=deadline, cancellation=cancellation
        )
        if current.binding.root_path != workspace.root_path:
            raise studio_artifact_workspace_changed()

    async def read_saved_output(
        self,
        task_id: str,
        index: int,
        user_id: int,
        deadline: MonotonicDeadline,
        cancellation: CancellationToken,
        *,
        maximum_bytes: int | None = None,
    ) -> tuple[StudioSavedOutput, bytes]:
        database = self._deps.database
        async with asyncio.timeout_at(deadline.deadline_monotonic):
            async with self._deps.read_locks.lock((task_id, index)):
                cancellation.raise_if_cancelled()
                saved = await database.read_owned_studio_artifact(user_id, task_id, index)
                if saved is None:
                    raise missing_artifact()
                await self.require_current_workspace(
                    saved.owner.account, saved.owner.workspace, deadline, cancellation
                )
                read_limit = saved.owner.maximum_bytes
                if maximum_bytes is not None:
                    read_limit = min(read_limit, maximum_bytes)
                if saved.receipt.file_identity.size > read_limit:
                    limit_failure = PayloadTooLargeError(
                        "The saved image exceeds the inspection source limit."
                    )
                    limit_failure.public_message = "The saved image exceeds the configured inspection limit. Ask an administrator to increase TOOLS.MCP.READ_IMAGE.MAX_SOURCE_BYTES before retrying."
                    raise limit_failure
                image_bytes = b""
                failure: SoAIError | None = None
                try:
                    image_bytes = await self._deps.read_receipt(
                        saved.receipt,
                        resources=self._deps.file_resources,
                        maximum_bytes=read_limit,
                        deadline=deadline,
                        cancellation=cancellation,
                        allow_matching_content=True,
                        owner_observes_result=True,
                    )
                except TaskCancelledError:
                    raise
                except SoAIError as exception:
                    failure = exception
                availability = (
                    ImageArtifactAvailability.AVAILABLE
                    if failure is None
                    else classify_receipt_observation(failure)
                )
                if availability is not None and saved.output.availability is not availability:
                    committed = await commit_studio_artifact_observations(
                        self._deps,
                        saved.owner,
                        (StudioArtifactObservation(saved.output, availability, epoch_ms()),),
                        deadline,
                    )
                    if index not in committed.indices:
                        raise studio_artifact_record_changed()
                current = await database.read_owned_studio_artifact(user_id, task_id, index)
                if (
                    current is None
                    or current.receipt != saved.receipt
                    or current.owner.workspace != saved.owner.workspace
                    or (
                        availability is not None and current.output.availability is not availability
                    )
                ):
                    raise studio_artifact_record_changed()
                await self.require_current_workspace(
                    current.owner.account, current.owner.workspace, deadline, cancellation
                )
                if failure is not None:
                    raise failure
                return saved, image_bytes


def _publication_refreshes(
    terminal: ImageTerminalResult, reconciling: set[int]
) -> dict[int, StudioOutputRefresh]:
    failures: dict[int, ErrorPublicPayload] = {}
    for failure in terminal.cleanup_failures:
        index = (failure.details or {}).get("index")
        if is_strict_int(index) and index not in failures:
            failures[index] = failure
    refreshed: dict[int, StudioOutputRefresh] = {}
    for output in terminal.execution.produced_artifacts:
        index = terminal.execution.global_output_index(output.index)
        if index not in reconciling:
            continue
        if output.receipt is not None:
            refreshed[index] = StudioOutputRefresh(
                index, StudioOutputRefreshOutcome.OBSERVED, receipt=output.receipt
            )
        elif index in failures:
            refreshed[index] = StudioOutputRefresh(
                index, StudioOutputRefreshOutcome.INCONCLUSIVE, failures[index]
            )
        elif output.publication is ImagePublicationState.UNCERTAIN:
            pending = FilePublicationUncertainError("Publication verification is still pending.")
            pending.public_message = "Verification of this output is still pending. Wait for cleanup to finish, then retry Verify."
            refreshed[index] = StudioOutputRefresh(
                index, StudioOutputRefreshOutcome.NOT_STARTED, project_public_error(pending)
            )
    for index in reconciling - refreshed.keys():
        refreshed[index] = StudioOutputRefresh(
            index,
            StudioOutputRefreshOutcome.INCONCLUSIVE,
            project_public_error(studio_artifact_record_changed()),
        )
    return refreshed
