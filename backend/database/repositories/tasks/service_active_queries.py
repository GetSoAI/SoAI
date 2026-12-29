"""SoAI - Database task repository active query service methods [backend/database/repositories/tasks/service_active_queries.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.tasks.type_catalog import TASK_TYPE_TEXT_TRANSLATION
from database.repositories.tasks import active_queries, counts, internal_protocols
from database.repositories.tasks.record_rejection import sync_reject_invalid_image_records
from database.repositories.tasks.translation_queue_replay import (
    sync_reject_invalid_translation_records,
)

if TYPE_CHECKING:
    from core.types.json import JSONDict

__all__ = (
    "count_running_orchestrated_inference_tasks_for_owner",
    "query_active_cancellation_ids",
    "query_active_tasks_by_type",
    "query_active_tasks_for_cancellation_id",
    "query_stuck_active_tasks",
)


async def query_active_tasks_for_cancellation_id(
    self: internal_protocols.DatabaseTasksQueueCoreOwnerProtocol,
    cancellation_id: str,
    *,
    after_created_at_ms: int = 0,
    after_task_id: str = "",
    limit: int = 1000,
) -> list[JSONDict]:
    return await self.core.reader.execute_read(
        active_queries.query_active_tasks_for_cancellation_id_keyset_query,
        cancellation_id,
        after_created_at_ms=after_created_at_ms,
        after_task_id=after_task_id,
        limit=limit,
    )


async def query_active_tasks_by_type(
    self: internal_protocols.DatabaseTasksQueueCoreOwnerProtocol,
    task_type: str,
    *,
    after_created_at_ms: int = 0,
    after_task_id: str = "",
    limit: int = 1000,
) -> list[JSONDict]:
    if task_type == TASK_TYPE_TEXT_TRANSLATION and after_task_id == "":
        await self.core.writer.queue_write_operation(sync_reject_invalid_translation_records)
    while True:
        page = await self.core.reader.execute_read(
            active_queries.query_active_tasks_by_type_keyset_query,
            task_type,
            after_created_at_ms=after_created_at_ms,
            after_task_id=after_task_id,
            limit=limit,
        )
        if not page.invalid_image_task_ids:
            return list(page.rows)
        await self.core.writer.queue_write_operation(
            sync_reject_invalid_image_records, page.invalid_image_task_ids
        )


async def count_running_orchestrated_inference_tasks_for_owner(
    self: internal_protocols.DatabaseTasksQueueCoreOwnerProtocol,
    owner_type: str,
    owner_id: str,
) -> int:
    return await self.core.reader.execute_read(
        counts.count_running_orchestrated_inference_tasks_for_owner_query,
        owner_type,
        owner_id,
    )


async def query_active_cancellation_ids(
    self: internal_protocols.DatabaseTasksQueueCoreOwnerProtocol,
    *,
    include_internal: bool,
    limit: int = 200000,
) -> list[str]:
    return await self.core.reader.execute_read(
        active_queries.query_active_cancellation_ids_query,
        include_internal=include_internal,
        limit=limit,
    )


async def query_stuck_active_tasks(
    self: internal_protocols.DatabaseTasksQueueCoreOwnerProtocol,
    cutoff_epoch_ms: int,
    exclude_owner_types: tuple[str, ...] = (),
    exclude_task_types: tuple[str, ...] = (),
    limit: int = 1000,
    *,
    discovery_restart_epoch_ms: int | None = None,
    after_updated_at_ms: int | None = None,
    after_task_id: str | None = None,
) -> list[JSONDict]:
    return await self.core.reader.execute_read(
        active_queries.query_stuck_active_tasks_query,
        cutoff_epoch_ms,
        exclude_owner_types,
        exclude_task_types,
        limit,
        discovery_restart_epoch_ms=discovery_restart_epoch_ms,
        after_updated_at_ms=after_updated_at_ms,
        after_task_id=after_task_id,
    )
