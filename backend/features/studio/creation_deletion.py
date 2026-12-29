"""SoAI - Durable Studio creation deletion worker [backend/features/studio/creation_deletion.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import time
from dataclasses import dataclass

from core.concurrency.bounded_blocking import BoundedBlockingPool
from core.concurrency.cancellation import CancellationToken, TaskCancelledError
from core.concurrency.context import create_system_cancellation_id
from core.concurrency.deadlines import deadline_after
from core.di.validation import require_dependencies
from core.errors.exception_logging import log_handled_exception
from core.errors.exceptions import (
    ConflictError,
    DurableDeliveryDeferredError,
    SecurityError,
    ServiceUnavailableError,
    SoAIError,
    SoAITimeoutError,
    StateError,
    ValidationError,
)
from core.errors.payload import ErrorPublicPayload
from core.errors.public_projection import apply_public_error_payload, project_public_error
from core.events.protocols import DurableEventDeliveryProtocol
from core.events.types_base import Event
from core.events.types_file_explorer import FileExplorerOperation, FileSystemChangedEvent
from core.events.types_tasks import (
    StudioDeletionInvalidationsRequestedEvent,
    StudioDeletionRequestedEvent,
)
from core.filesystem.operation_errors import build_filesystem_operation_error
from core.logging.trace import get_logger
from core.runtime.soai_identifiers import create_prefixed_hex_id, create_system_id
from core.state.errors import (
    DatabaseQueueSaturatedError,
    DatabaseTimeoutError,
    DatabaseUnavailableError,
    DatabaseWriteAcceptanceUnresolvedError,
)
from core.studio.deletion import (
    StudioDeletionPhase,
    build_studio_deletion_expired_error,
    read_studio_deletion_request,
    studio_deletion_attempt_expired,
)
from core.studio.deletion_journal import (
    StudioRemovalEntry,
    StudioRemovalState,
)
from core.studio.deletion_work import (
    STUDIO_RETAINED_REMOVAL_SUMMARY_LIMIT,
    StudioDeletionPurge,
    StudioDeletionReceipt,
    StudioDeletionTarget,
    StudioDeletionWork,
)
from core.studio.protocols import (
    StudioAccountImageSettlement,
)
from core.studio.protocols_storage import (
    DatabaseStudioDeletionsProtocol,
    StudioRemovalAnnouncementProtocol,
    StudioWorkspaceRemovalProtocol,
)
from core.tasks.protocols import TaskRegistryProtocol
from core.tasks.task_cancellation import request_task_cancellation
from core.timing.constants import LOCAL_IO_TIMEOUT_SEC
from core.timing.epoch import epoch_ms
from core.types.json import JSONDict, JSONValue
from features.studio.deletion_settlement import settle_studio_private_resources

__all__ = ("StudioCreationDeletion", "StudioCreationDeletionDependencies")

LOGGER_NAME = "SoAI.features.studio.creation_deletion"
OPERATION_STUDIO_CREATION_DELETION = "studio.creation_deletion"
_STEP_BUDGET_SEC = 3.0
_TRANSIENT_FAILURES = (
    TimeoutError,
    SoAITimeoutError,
    ServiceUnavailableError,
    TaskCancelledError,
    DatabaseQueueSaturatedError,
    DatabaseTimeoutError,
    DatabaseUnavailableError,
    DatabaseWriteAcceptanceUnresolvedError,
)


@dataclass(frozen=True, slots=True)
class StudioCreationDeletionDependencies:
    deletions: DatabaseStudioDeletionsProtocol
    registry: TaskRegistryProtocol
    durable_delivery: DurableEventDeliveryProtocol
    settle_private_resources: StudioAccountImageSettlement
    remove_output: StudioWorkspaceRemovalProtocol
    announce_removal: StudioRemovalAnnouncementProtocol
    pool: BoundedBlockingPool

    def __post_init__(self) -> None:
        require_dependencies(
            owner="StudioCreationDeletionDependencies",
            deletions=self.deletions,
            registry=self.registry,
            durable_delivery=self.durable_delivery,
            settle_private_resources=self.settle_private_resources,
            remove_output=self.remove_output,
            announce_removal=self.announce_removal,
            pool=self.pool,
        )


def _retained_failure(entries: tuple[StudioRemovalEntry, ...]) -> ConflictError:
    failure = ConflictError("Studio creation files changed and were preserved.")
    retained: list[JSONValue] = [
        {
            "index": entry.index,
            "path": entry.receipt.virtual_path,
            "reason": entry.retention.value if entry.retention is not None else None,
            "recovery_reference": entry.capture_name,
        }
        for entry in entries[:STUDIO_RETAINED_REMOVAL_SUMMARY_LIMIT]
    ]
    apply_public_error_payload(
        failure,
        ErrorPublicPayload(
            code=failure.code,
            message=(
                "Some files changed or could not be verified, so they were kept and the creation "
                "was not deleted. Review the listed files in Files, then retry the deletion."
            ),
            details={
                "reason": "studio_deletion_files_retained",
                "retained": retained,
                "retained_truncated": len(entries) > STUDIO_RETAINED_REMOVAL_SUMMARY_LIMIT,
            },
            http_status=409,
        ),
    )
    return failure


class StudioCreationDeletion:
    def __init__(self, deps: StudioCreationDeletionDependencies) -> None:
        self._deps = deps

    async def start(self) -> None:
        self._deps.durable_delivery.subscribe(StudioDeletionRequestedEvent, self._advance)
        self._deps.durable_delivery.subscribe(
            StudioDeletionInvalidationsRequestedEvent, self._advance_source_invalidations
        )

    async def _advance_source_invalidations(self, event: Event) -> None:
        if isinstance(event, StudioDeletionInvalidationsRequestedEvent):
            await self._deps.deletions.advance_source_invalidations(
                event.user_id, event.task_id, event.after_task_id
            )

    async def request(self, user_id: int, payload: JSONDict) -> StudioDeletionReceipt:
        return await self._deps.deletions.admit(user_id, read_studio_deletion_request(payload))

    async def status(self, user_id: int, request_id: str) -> JSONDict:
        return await self._deps.deletions.read_receipt(user_id, request_id)

    async def settle_account_evidence(self, task_id: str) -> bool:
        deletions = self._deps.deletions
        recorded = await deletions.read_account_evidence(task_id)
        if recorded is None:
            return await deletions.settle_account_evidence(task_id, None, None)
        updated = await self._remove(recorded, authorize=False)
        if updated == recorded:
            return False
        return await deletions.settle_account_evidence(task_id, recorded, updated)

    async def _remove(self, entry: StudioRemovalEntry, *, authorize: bool) -> StudioRemovalEntry:
        return await self._deps.remove_output(
            entry,
            authorize_new_mutation=authorize,
            pool=self._deps.pool,
            deadline=deadline_after(LOCAL_IO_TIMEOUT_SEC),
            cancellation=CancellationToken(
                create_system_cancellation_id("studio-creation-deletion"),
                owner="studio-creation-deletion",
            ),
        )

    async def _advance(self, event: Event) -> None:
        if not isinstance(event, StudioDeletionRequestedEvent):
            return
        work = await self._deps.deletions.read_work(event.request_id)
        if work is None or not work.targets:
            return
        if work.user_id != event.user_id:
            raise ValidationError("A Studio deletion event names another account.")
        if event.step < work.step:
            return
        if event.step != work.step:
            raise ValidationError("A Studio deletion event names a future step.")
        started = time.monotonic()
        progressed = work.sweep_progressed
        after_task_id = work.after_task_id
        retry: Exception | None = None
        for target in work.targets:
            if after_task_id is not None and target.task_id <= after_task_id:
                continue
            if (
                time.monotonic() - started >= _STEP_BUDGET_SEC
                and after_task_id != work.after_task_id
            ):
                await self._deps.deletions.continue_work(
                    work.request_id,
                    event.step,
                    after_task_id=after_task_id,
                    sweep_progressed=progressed,
                )
                return
            try:
                progressed = await self._step(work, target) or progressed
            except _TRANSIENT_FAILURES as failure:
                retry = retry or failure
            after_task_id = target.task_id
        if progressed or work.after_task_id is not None:
            await self._deps.deletions.continue_work(
                work.request_id, event.step, defer=not progressed
            )
        if progressed:
            return
        raise DurableDeliveryDeferredError(
            "Studio creation deletion is waiting for active image work to settle."
        ) from retry

    async def _step(self, work: StudioDeletionWork, target: StudioDeletionTarget) -> bool:
        expired = studio_deletion_attempt_expired(target.attempt_started_at_ms, now_ms=epoch_ms())
        try:
            if target.phase is StudioDeletionPhase.PENDING:
                return await self._deps.deletions.begin_cancelling(work.request_id, target.task_id)
            if target.phase is StudioDeletionPhase.CANCELLING:
                if expired:
                    return await self._fail(work, target, build_studio_deletion_expired_error())
                return await self._cancel(work, target)
            return await self._clean(work, target, expired)
        except _TRANSIENT_FAILURES as failure:
            if not expired:
                raise
            return await self._fail(work, target, failure)
        except (SoAIError, OSError) as failure:
            return await self._fail(work, target, failure)

    async def _cancel(self, work: StudioDeletionWork, target: StudioDeletionTarget) -> bool:
        registry = self._deps.registry
        task = await registry.get(target.task_id, force_refresh=True)
        if task is None:
            raise StateError("A claimed Studio creation is no longer recorded.")
        if not task.status.is_terminal():
            await request_task_cancellation(
                registry, target.task_id, "The Studio creation is being deleted."
            )
            return False
        await settle_studio_private_resources(registry, self._deps.settle_private_resources, task)
        return await self._deps.deletions.begin_cleaning(work.request_id, target.task_id)

    async def _clean(
        self, work: StudioDeletionWork, target: StudioDeletionTarget, expired: bool
    ) -> bool:
        if not target.inventory_ready:
            raise StateError("A cleaning Studio deletion has no file inventory.")
        entry = target.entry
        if entry is None:
            if target.has_retained_entries:
                retained = await self._deps.deletions.read_retained_removals(target.task_id)
                return await self._fail(work, target, _retained_failure(retained))
            purge = await self._deps.deletions.purge_target(work.request_id, target.task_id)
            if purge is StudioDeletionPurge.PURGED:
                await self._deps.registry.forget_purged_task(target.task_id)
            if purge is StudioDeletionPurge.BLOCKED:
                raise StateError("The Studio creation could not be purged after file removal.")
            return True
        refusal: SoAIError | None = build_studio_deletion_expired_error() if expired else None
        if refusal is None:
            try:
                await self._deps.deletions.require_removal_authority(work.user_id, target.task_id)
            except (SecurityError, ValidationError) as failure:
                refusal = failure
        if entry.state is StudioRemovalState.PENDING:
            if refusal is not None:
                return await self._fail(work, target, refusal)
            capture = f"{create_prefixed_hex_id('removal', separator='-')}-{entry.index}"
            return await self._checkpoint(
                work,
                target,
                entry,
                entry.transition(StudioRemovalState.MOVING, capture_name=capture),
            )
        advanced = await self._remove(entry, authorize=refusal is None)
        committed = await self._checkpoint(work, target, entry, advanced)
        left_workspace = entry.state is StudioRemovalState.MOVING and advanced.state in {
            StudioRemovalState.CAPTURED,
            StudioRemovalState.REMOVED,
        }
        if committed and left_workspace:
            await self._deps.announce_removal(
                FileSystemChangedEvent(
                    operation=FileExplorerOperation.DELETE,
                    virtual_path=entry.receipt.virtual_path,
                    is_directory=False,
                    workspace_root_path=entry.receipt.root_path,
                )
            )
        return committed

    async def _checkpoint(
        self,
        work: StudioDeletionWork,
        target: StudioDeletionTarget,
        expected: StudioRemovalEntry,
        updated: StudioRemovalEntry,
    ) -> bool:
        return await self._deps.deletions.checkpoint_removal(
            work.request_id, target.task_id, expected, updated
        )

    async def _fail(
        self,
        work: StudioDeletionWork,
        target: StudioDeletionTarget,
        failure: SoAIError | OSError,
    ) -> bool:
        trace_id = create_system_id(
            subsystem="studio_deletion", owner=work.request_id, include_random_suffix=True
        )
        error = (
            failure if isinstance(failure, SoAIError) else build_filesystem_operation_error(failure)
        )
        log_handled_exception(
            get_logger(LOGGER_NAME),
            failure,
            message="Studio creation deletion stopped; its records and unverified files were kept.",
            operation=OPERATION_STUDIO_CREATION_DELETION,
            details={
                "request_id": work.request_id,
                "task_id": target.task_id,
                "trace_id": trace_id,
            },
            level="warning",
        )
        payload = project_public_error(error, trace_id=trace_id).to_dict()
        return await self._deps.deletions.fail_target(work.request_id, target.task_id, payload)
