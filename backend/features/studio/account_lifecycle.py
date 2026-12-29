"""SoAI - Durable deleted-account Studio settlement [backend/features/studio/account_lifecycle.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import time
from dataclasses import dataclass

from core.di.validation import require_dependencies
from core.errors.exceptions import DurableDeliveryDeferredError, StateError, ValidationError
from core.events.protocols import DurableEventDeliveryProtocol
from core.events.types_base import Event
from core.events.types_tasks import StudioAccountCleanupRequestedEvent
from core.events.types_webui import UserDeletedEvent
from core.studio.deletion_work import StudioDeletionPurge
from core.studio.protocols import (
    StudioAccountImageSettlement,
)
from core.studio.protocols_storage import (
    StudioDeletionEvidenceSettlementProtocol,
    StudioImageAccountTasksProtocol,
)
from core.tasks.protocols import TaskRegistryProtocol
from core.tasks.task_cancellation import request_task_cancellation
from features.studio.deletion_settlement import settle_studio_private_resources

__all__ = ("StudioAccountLifecycle", "StudioAccountLifecycleDependencies")

_ACCOUNT_CLEANUP_TURN_SEC = 3.0


@dataclass(frozen=True, slots=True)
class StudioAccountLifecycleDependencies:
    tasks: StudioImageAccountTasksProtocol
    registry: TaskRegistryProtocol
    durable_delivery: DurableEventDeliveryProtocol
    settle_private_resources: StudioAccountImageSettlement
    settle_deletion_evidence: StudioDeletionEvidenceSettlementProtocol

    def __post_init__(self) -> None:
        require_dependencies(
            owner="StudioAccountLifecycleDependencies",
            tasks=self.tasks,
            registry=self.registry,
            durable_delivery=self.durable_delivery,
            settle_private_resources=self.settle_private_resources,
            settle_deletion_evidence=self.settle_deletion_evidence,
        )


class StudioAccountLifecycle:
    def __init__(self, deps: StudioAccountLifecycleDependencies) -> None:
        self._deps = deps

    async def start(self) -> None:
        self._deps.durable_delivery.subscribe(UserDeletedEvent, self._handle_account_removed)
        self._deps.durable_delivery.subscribe(
            StudioAccountCleanupRequestedEvent, self._handle_account_removed
        )

    async def _handle_account_removed(self, event: Event) -> None:
        if not isinstance(event, UserDeletedEvent | StudioAccountCleanupRequestedEvent):
            return
        unresolved = False
        first_record_failure: StateError | ValidationError | OSError | None = None
        after_task_id = (
            event.after_task_id if isinstance(event, StudioAccountCleanupRequestedEvent) else ""
        )
        tasks = self._deps.tasks
        task_ids = await tasks.list_deleted_account_studio_tasks(
            event.user_id, after_task_id=after_task_id
        )
        started = time.monotonic()
        for task_id in task_ids:
            try:
                purge = await self._settle_deleted_account_task(event.user_id, task_id)
                while (
                    purge is StudioDeletionPurge.CONTINUE
                    and time.monotonic() - started < _ACCOUNT_CLEANUP_TURN_SEC
                ):
                    purge = await tasks.purge_deleted_account_studio_task(event.user_id, task_id)
                if purge is StudioDeletionPurge.PURGED:
                    await self._deps.registry.forget_purged_task(task_id)
            except (StateError, ValidationError, OSError) as failure:
                first_record_failure = first_record_failure or failure
                unresolved = True
            else:
                unresolved = unresolved or purge is not StudioDeletionPurge.PURGED
            after_task_id = task_id
            if time.monotonic() - started >= _ACCOUNT_CLEANUP_TURN_SEC:
                break
        if task_ids and (after_task_id != task_ids[-1] or len(task_ids) == 100):
            await tasks.continue_deleted_account_studio_cleanup(
                event.user_id, after_task_id, event.event_id, event.timestamp
            )
        if unresolved:
            raise DurableDeliveryDeferredError(
                "Deleted-account image work still owns runtime or private resources; retry after settlement."
            ) from first_record_failure

    async def _settle_deleted_account_task(self, user_id: int, task_id: str) -> StudioDeletionPurge:
        current = await request_task_cancellation(
            self._deps.registry, task_id, "The image job owner account was removed."
        )
        if current is not None and "image_record_rejected" in current.metadata:
            return StudioDeletionPurge.BLOCKED
        if current is not None and current.status.is_terminal():
            await settle_studio_private_resources(
                self._deps.registry, self._deps.settle_private_resources, current
            )
        if not await self._deps.settle_deletion_evidence(task_id):
            return StudioDeletionPurge.BLOCKED
        return await self._deps.tasks.purge_deleted_account_studio_task(user_id, task_id)
