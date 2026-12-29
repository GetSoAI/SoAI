"""SoAI - Database task lifecycle write boundary [backend/database/repositories/tasks/service_lifecycle.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.attachments.attachment_event_payloads import knowledge_attachment_changed_event
from database.repositories.openai_responses.background_task_finalization import (
    sync_reconcile_all_terminal_background_responses,
)
from database.repositories.tasks import crud, finalization
from database.repositories.tasks.internal_protocols import (
    DatabaseTasksCoreAndSecretsOwnerProtocol,
)
from database.repositories.users.domain_event_outbox_dispatch_signal import (
    notify_domain_event_outbox_dispatch_requested,
)
from database.repositories.users.notifications_value_validation import (
    read_max_notifications_per_user,
)

if TYPE_CHECKING:
    from core.database.task_requests import (
        CreateUnifiedTaskRequest,
        UnifiedTaskFinalizationWriteResult,
    )
    from core.notifications.model_pool_observations import ModelPoolObservation
    from core.studio.image_terminal_result import ImageFinalizationClaim
    from core.tasks.interaction_mutations import ConversationInteractionMutation
    from core.translation.lifecycle import TranslationFinalizationClaim
    from core.types.json import JSONDict

__all__ = (
    "cleanup_expired_unified_tasks",
    "create_unified_task",
    "delete_unified_task",
    "finalize_unified_task",
    "reconcile_terminal_background_responses",
    "update_unified_task_status",
)


async def create_unified_task(
    self: DatabaseTasksCoreAndSecretsOwnerProtocol,
    request: CreateUnifiedTaskRequest,
) -> bool:
    return await self.core.writer.queue_write_operation(
        crud.sync_create_unified_task,
        request,
    )


async def update_unified_task_status(
    self: DatabaseTasksCoreAndSecretsOwnerProtocol,
    task_id: str,
    status: str,
    status_message: str | None = None,
    progress_current: int | None = None,
    progress_total: int | None = None,
    progress_details: str | None = None,
    *,
    expected_image_execution: JSONDict | None = None,
) -> bool:
    return await self.core.writer.queue_write_operation(
        crud.sync_update_unified_task_status,
        task_id,
        status,
        status_message,
        progress_current,
        progress_total,
        progress_details,
        retain_resources_until_complete=True,
        expected_image_execution=expected_image_execution,
    )


async def finalize_unified_task(
    self: DatabaseTasksCoreAndSecretsOwnerProtocol,
    task_id: str,
    status: str,
    result: str | None = None,
    error_code: int | None = None,
    error_type: str | None = None,
    error_message: str | None = None,
    status_message: str | None = None,
    mutation_fencing_token: int | None = None,
    interaction_mutation: ConversationInteractionMutation | None = None,
    public_error_message: str | None = None,
    image_finalization: ImageFinalizationClaim | None = None,
    translation_finalization: TranslationFinalizationClaim | None = None,
    pool_observation: ModelPoolObservation | None = None,
) -> UnifiedTaskFinalizationWriteResult:
    result_write = await self.core.writer.queue_write_operation(
        finalization.sync_finalize_unified_task,
        self.fernets,
        task_id,
        status,
        result,
        error_code,
        error_type,
        error_message,
        status_message,
        mutation_fencing_token,
        interaction_mutation,
        public_error_message,
        image_finalization,
        translation_finalization,
        read_max_notifications_per_user(self.config),
        pool_observation,
        retain_resources_until_complete=translation_finalization is not None,
    )

    if result_write.updated:
        notify_domain_event_outbox_dispatch_requested(self.event_bus)
        if self.event_bus is not None:
            for summary in result_write.knowledge_attachment_updates:
                await self.event_bus.publish(knowledge_attachment_changed_event(summary))
    return result_write


async def reconcile_terminal_background_responses(
    self: DatabaseTasksCoreAndSecretsOwnerProtocol,
) -> int:
    return await self.core.writer.queue_write_operation(
        sync_reconcile_all_terminal_background_responses,
    )


async def delete_unified_task(
    self: DatabaseTasksCoreAndSecretsOwnerProtocol,
    task_id: str,
) -> bool:
    return await self.core.writer.queue_write_operation(
        crud.sync_delete_unified_task,
        task_id,
    )


async def cleanup_expired_unified_tasks(
    self: DatabaseTasksCoreAndSecretsOwnerProtocol,
) -> tuple[str, ...]:
    return await self.core.writer.queue_write_operation(
        crud.sync_cleanup_expired_unified_tasks,
        retain_resources_until_complete=True,
    )
