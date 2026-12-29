"""SoAI - Atomic unified-task finalization and terminal notifications [backend/database/repositories/tasks/finalization.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3
from functools import partial
from typing import TYPE_CHECKING

from cryptography.fernet import Fernet

from core.database.task_requests import UnifiedTaskFinalizationWriteResult
from core.errors.exceptions import StateError
from core.notifications.model_pool_observations import ModelPoolObservation
from core.tasks.enums import TaskStatus
from core.tasks.task_public_fields import TaskTerminalFields
from core.tasks.type_catalog import (
    TASK_TYPE_BACKGROUND_JOB,
    TASK_TYPE_RAG_DOCUMENT_UPLOAD,
    TASK_TYPE_RAG_REINDEX,
    TASK_TYPE_RAG_WEB_FETCH_INGEST,
)
from database.core.sqlite_values import SQLiteRowDict
from database.repositories.tasks.discovery_notifications import (
    sync_create_model_discovery_terminal_notifications,
)
from database.repositories.tasks.download_notifications import (
    sync_create_model_download_terminal_notification,
)
from database.repositories.tasks.studio_notifications import sync_notify_studio_image_terminal
from database.repositories.tasks.terminal_commit import sync_commit_task_finalization
from database.repositories.users.conversation_attachment_knowledge_producer import (
    sync_finalize_knowledge_attachment_producer,
)
from database.repositories.users.knowledge_notifications import sync_notify_knowledge_task_terminal
from database.repositories.users.notification_model_pool import sync_apply_model_pool_observation

if TYPE_CHECKING:
    from core.studio.image_terminal_result import ImageFinalizationClaim
    from core.tasks.interaction_mutations import ConversationInteractionMutation
    from core.translation.lifecycle import TranslationFinalizationClaim
    from core.types.json import JSONDict

__all__ = ("sync_finalize_unified_task",)


def sync_finalize_unified_task(
    conn: sqlite3.Connection,
    fernets: tuple[Fernet, ...],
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
    notification_max_per_user: int = 1000,
    pool_observation: ModelPoolObservation | None = None,
) -> UnifiedTaskFinalizationWriteResult:
    return sync_commit_task_finalization(
        conn=conn,
        fernets=fernets,
        task_id=task_id,
        status=status,
        result=result,
        error_code=error_code,
        error_type=error_type,
        error_message=error_message,
        status_message=status_message,
        mutation_fencing_token=mutation_fencing_token,
        interaction_mutation=interaction_mutation,
        public_error_message=public_error_message,
        image_finalization=image_finalization,
        translation_finalization=translation_finalization,
        notification_max_per_user=notification_max_per_user,
        terminal_notification=partial(_notify_terminal_task, pool_observation=pool_observation),
    )


def _notify_terminal_task(
    connection: sqlite3.Connection,
    row: SQLiteRowDict | None,
    fields: TaskTerminalFields,
    result: str | None,
    image_submission_namespace: str | None,
    now_ms: int,
    max_per_user: int,
    *,
    pool_observation: ModelPoolObservation | None,
) -> tuple[JSONDict, ...]:
    knowledge_updates: tuple[JSONDict, ...] = ()
    if row is not None and row.get("task_type") in {
        TASK_TYPE_BACKGROUND_JOB,
        TASK_TYPE_RAG_DOCUMENT_UPLOAD,
        TASK_TYPE_RAG_REINDEX,
        TASK_TYPE_RAG_WEB_FETCH_INGEST,
    }:
        task_id = row["task_id"]
        if not isinstance(task_id, str):
            raise StateError("Knowledge task finalization requires its accepted identity.")
        knowledge_updates = sync_finalize_knowledge_attachment_producer(
            connection, task_id, fields.status.value, now_ms
        )
        sync_notify_knowledge_task_terminal(connection, task_id, now_ms, max_per_user)
    if row is not None and image_submission_namespace is not None:
        sync_notify_studio_image_terminal(
            connection, row, image_submission_namespace, now_ms, max_per_user
        )
    sync_create_model_discovery_terminal_notifications(
        connection, row, fields, result, now_ms, max_per_user
    )
    sync_create_model_download_terminal_notification(
        connection,
        row,
        terminal_fields=fields,
        result=result,
        created_at_ms=now_ms,
        max_per_user=max_per_user,
    )
    if pool_observation is not None:
        expected_status = (
            TaskStatus.COMPLETED
            if pool_observation.outcome == "executed"
            else TaskStatus.FAILED if pool_observation.outcome == "exhausted" else None
        )
        if (
            row is None
            or row.get("task_id") != pool_observation.task_id
            or fields.status is not expected_status
        ):
            raise StateError("Pool observation requires its winning task terminal outcome.")
        sync_apply_model_pool_observation(connection, pool_observation, now_ms, max_per_user)

    return knowledge_updates
