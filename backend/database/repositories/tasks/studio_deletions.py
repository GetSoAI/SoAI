"""SoAI - Studio creation deletion repository [backend/database/repositories/tasks/studio_deletions.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.mutations.identifiers import require_mutation_request_id
from core.users.user_id import require_strict_user_id
from database.repositories.tasks.studio_deletion_admission import (
    read_studio_deletion_receipt_query,
    sync_admit_studio_deletion,
)
from database.repositories.tasks.studio_deletion_invalidations import (
    sync_advance_studio_source_invalidations,
)
from database.repositories.tasks.studio_deletion_progress import (
    read_studio_account_evidence_query,
    read_studio_deletion_work_query,
    read_studio_retained_removals_query,
    require_studio_removal_authority_query,
    sync_begin_studio_deletion_cancelling,
    sync_checkpoint_studio_removal,
    sync_continue_studio_deletion,
    sync_fail_studio_deletion_target,
    sync_settle_studio_account_evidence,
)
from database.repositories.tasks.studio_deletion_purge import (
    sync_begin_studio_deletion_cleaning,
    sync_purge_studio_deletion_target,
)
from database.repositories.users.domain_event_outbox_dispatch_signal import (
    notify_domain_event_outbox_dispatch_requested,
)

if TYPE_CHECKING:
    from core.studio.deletion import StudioDeletionRequest
    from core.studio.deletion_journal import StudioRemovalEntry
    from core.studio.deletion_work import (
        StudioDeletionPurge,
        StudioDeletionReceipt,
        StudioDeletionWork,
    )
    from core.types.json import JSONDict
    from database.repositories.dependencies import DatabaseRepositoryDependencies

__all__ = ("DatabaseStudioDeletions",)


class DatabaseStudioDeletions:
    def __init__(self, deps: DatabaseRepositoryDependencies) -> None:
        self._core = deps.core
        self._event_bus = deps.event_bus

    def _notify(self) -> None:
        notify_domain_event_outbox_dispatch_requested(self._event_bus)

    async def admit(self, user_id: int, request: StudioDeletionRequest) -> StudioDeletionReceipt:
        receipt = await self._core.writer.queue_write_operation(
            sync_admit_studio_deletion,
            require_strict_user_id(user_id),
            request,
            retain_resources_until_complete=True,
        )
        self._notify()
        return receipt

    async def read_receipt(self, user_id: int, request_id: str) -> JSONDict:
        return await self._core.reader.execute_read(
            read_studio_deletion_receipt_query,
            require_strict_user_id(user_id),
            require_mutation_request_id(request_id),
        )

    async def read_work(self, request_id: str) -> StudioDeletionWork | None:
        return await self._core.reader.execute_read(read_studio_deletion_work_query, request_id)

    async def begin_cancelling(self, request_id: str, task_id: str) -> bool:
        changed = await self._core.writer.queue_write_operation(
            sync_begin_studio_deletion_cancelling, request_id, task_id
        )
        self._notify()
        return changed

    async def begin_cleaning(self, request_id: str, task_id: str) -> bool:
        changed = await self._core.writer.queue_write_operation(
            sync_begin_studio_deletion_cleaning, request_id, task_id
        )
        self._notify()
        return changed

    async def checkpoint_removal(
        self,
        request_id: str,
        task_id: str,
        expected: StudioRemovalEntry,
        updated: StudioRemovalEntry,
    ) -> bool:
        return await self._core.writer.queue_write_operation(
            sync_checkpoint_studio_removal,
            request_id,
            task_id,
            expected,
            updated,
            retain_resources_until_complete=True,
        )

    async def fail_target(self, request_id: str, task_id: str, error: JSONDict) -> bool:
        changed = await self._core.writer.queue_write_operation(
            sync_fail_studio_deletion_target, request_id, task_id, error
        )
        self._notify()
        return changed

    async def purge_target(self, request_id: str, task_id: str) -> StudioDeletionPurge:
        result = await self._core.writer.queue_write_operation(
            sync_purge_studio_deletion_target,
            request_id,
            task_id,
            retain_resources_until_complete=True,
        )
        self._notify()
        return result

    async def continue_work(
        self,
        request_id: str,
        expected_step: int,
        *,
        after_task_id: str | None = None,
        sweep_progressed: bool = False,
        defer: bool = False,
    ) -> None:
        await self._core.writer.queue_write_operation(
            sync_continue_studio_deletion,
            request_id,
            expected_step,
            after_task_id,
            sweep_progressed,
            defer,
        )
        self._notify()

    async def require_removal_authority(self, user_id: int, task_id: str) -> None:
        await self._core.reader.execute_read(
            require_studio_removal_authority_query, require_strict_user_id(user_id), task_id
        )

    async def read_retained_removals(self, task_id: str) -> tuple[StudioRemovalEntry, ...]:
        return await self._core.reader.execute_read(read_studio_retained_removals_query, task_id)

    async def read_account_evidence(self, task_id: str) -> StudioRemovalEntry | None:
        return await self._core.reader.execute_read(read_studio_account_evidence_query, task_id)

    async def settle_account_evidence(
        self, task_id: str, expected: StudioRemovalEntry | None, updated: StudioRemovalEntry | None
    ) -> bool:
        return await self._core.writer.queue_write_operation(
            sync_settle_studio_account_evidence,
            task_id,
            expected,
            updated,
            retain_resources_until_complete=True,
        )

    async def advance_source_invalidations(
        self, user_id: int, task_id: str, after_task_id: str
    ) -> None:
        await self._core.writer.queue_write_operation(
            sync_advance_studio_source_invalidations,
            require_strict_user_id(user_id),
            task_id,
            after_task_id,
        )
        self._notify()
