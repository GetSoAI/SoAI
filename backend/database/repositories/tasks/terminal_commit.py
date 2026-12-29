"""SoAI - Lightweight atomic terminal writes for unified and owned tasks [backend/database/repositories/tasks/terminal_commit.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3
from typing import TYPE_CHECKING

from cryptography.fernet import Fernet

from core.database.task_requests import UnifiedTaskFinalizationWriteResult
from core.errors.error_types import ErrorType
from core.errors.exceptions import StateError
from core.serialization.json import serialize_json_compact_stable_strict
from core.tasks.enums import TaskStatus
from core.tasks.status_policy import ACTIVE_TASK_STATUS_VALUES, active_task_status_placeholders
from core.tasks.task_public_fields import TaskTerminalFields
from core.tasks.type_catalog import TASK_TYPE_CONVERSATION_PDF_EXPORT, TASK_TYPE_TEXT_TO_SPEECH
from core.timing.epoch import epoch_ms
from core.users.user_id import require_strict_user_id
from core.validation.strict_numbers import require_positive_int_strict
from database.core.query_execution import sync_fetch_one_as_dict
from database.core.sqlite_values import SQLiteRowDict
from database.repositories.tasks.conversation_interaction_finalization import (
    sync_apply_conversation_interaction_mutation,
)
from database.repositories.tasks.conversation_interaction_wake import (
    sync_wake_conversation_input_for_terminal_interaction,
)
from database.repositories.tasks.image_finalization import resolve_image_finalization
from database.repositories.tasks.model_discovery import resolve_model_discovery_terminal_result
from database.repositories.tasks.mutation_finalization import sync_finalize_mutation_for_task
from database.repositories.tasks.orchestrator_queue_phases import (
    sync_finalize_orchestrator_queue_item,
)
from database.repositories.tasks.translation_finalization import resolve_translation_finalization
from database.repositories.tasks.translation_workspace import settle_translation_workspace

if TYPE_CHECKING:
    from collections.abc import Callable

    from core.studio.image_terminal_result import ImageFinalizationClaim
    from core.tasks.interaction_mutations import ConversationInteractionMutation
    from core.translation.lifecycle import TranslationFinalizationClaim
    from core.types.json import JSONDict
    from database.core.sqlite_values import SQLiteValue

__all__ = ("sync_commit_task_finalization", "sync_interrupt_owned_task")


def sync_commit_task_finalization(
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
    *,
    terminal_notification: (
        Callable[
            [
                sqlite3.Connection,
                SQLiteRowDict | None,
                TaskTerminalFields,
                str | None,
                str | None,
                int,
                int,
            ],
            tuple[JSONDict, ...],
        ]
        | None
    ),
) -> UnifiedTaskFinalizationWriteResult:
    if mutation_fencing_token is not None:
        require_positive_int_strict(
            mutation_fencing_token,
            error_message="Task finalization requires a positive mutation fencing token.",
        )
    if (
        terminal_notification is None
        and image_finalization is None
        and translation_finalization is None
    ):
        raise StateError(
            "Task finalization requires its terminal notification owner or an accepted owned-operation claim."
        )
    now = epoch_ms()
    cursor = conn.execute("SELECT * FROM unified_tasks WHERE task_id = ?", (task_id,))
    cursor.row_factory = sqlite3.Row
    row = sync_fetch_one_as_dict(cursor)
    if (
        row is not None
        and row.get("task_type") == TASK_TYPE_CONVERSATION_PDF_EXPORT
        and row.get("cancellation_requested_at_ms") is not None
        and status in (TaskStatus.COMPLETED, TaskStatus.FAILED)
    ):
        status = TaskStatus.CANCELLED.value
        result = None
        error_code = error_type = error_message = public_error_message = None
        status_message = "PDF export cancelled"
    fields = TaskTerminalFields(
        status=TaskStatus(status),
        error_code=error_code,
        error_type=error_type,
        error_message=error_message,
        status_message=status_message,
        public_error_message=public_error_message,
    )
    image_decision = resolve_image_finalization(conn, row, fields, image_finalization, now)
    translation_decision = resolve_translation_finalization(
        conn, row, status, translation_finalization, now
    )
    committed_result = (
        image_decision.terminal.to_dict()
        if image_decision.terminal is not None
        else translation_decision.result
    )
    discovery_result = resolve_model_discovery_terminal_result(conn, task_id, row, result)
    if discovery_result is not None:
        committed_result = discovery_result
    if committed_result is not None:
        result = serialize_json_compact_stable_strict(
            committed_result, ensure_ascii=translation_decision.result is None
        )
    image_cleanup_assignment = ""
    image_cleanup_parameters: tuple[SQLiteValue, ...] = ()
    if image_decision.terminal is not None:
        image_cleanup_assignment = "resource_cleanup_pending = ?,"
        image_cleanup_parameters = (not image_decision.terminal.settled,)
    mutation_claim_predicate = ""
    mutation_claim_parameters: tuple[SQLiteValue, ...] = ()
    if mutation_fencing_token is not None:
        mutation_claim_predicate = """AND EXISTS (
                   SELECT 1 FROM mutation_admissions
                   WHERE accepted_task_id = ?
                     AND lifecycle_status = 'running'
                     AND fencing_token = ?
                     AND claim_owner IS NOT NULL
        )"""
        mutation_claim_parameters = (task_id, mutation_fencing_token)
    else:
        mutation_claim_predicate = """AND NOT EXISTS (
                   SELECT 1 FROM mutation_admissions
                   WHERE accepted_task_id = ?
                     AND lifecycle_status = 'running'
               )"""
        mutation_claim_parameters = (task_id,)
    pending_timeout = (
        row is not None
        and row.get("status") == TaskStatus.AWAITING_SCHEDULER
        and fields.status is TaskStatus.FAILED
        and error_code == 504
    )
    cancellation_predicate = (
        "AND cancellation_requested_at_ms IS NULL"
        if pending_timeout
        or (
            row is not None
            and row.get("task_type") == TASK_TYPE_TEXT_TO_SPEECH
            and fields.status is TaskStatus.COMPLETED
        )
        else ""
    )
    updated = (
        conn.execute(
            f"""
            UPDATE unified_tasks
               SET status = ?,
                   result = ?,
                   {image_cleanup_assignment}
                   error_code = ?,
                   error_type = ?,
                   error_message = ?,
                   public_error_message = ?,
                   status_message = ?,
                   updated_at_ms = ?,
                   completed_at_ms = ?,
                   orchestration_state = NULL,
                   progress_current = CASE
                       WHEN progress_total IS NOT NULL THEN progress_total
                       ELSE progress_current
                   END
             WHERE task_id = ?
               AND status IN ({active_task_status_placeholders()})
               AND ? = 1
               {cancellation_predicate}
               {mutation_claim_predicate}
            """,
            (
                status,
                result,
                *image_cleanup_parameters,
                error_code,
                error_type,
                error_message,
                public_error_message,
                status_message,
                now,
                now,
                task_id,
                *ACTIVE_TASK_STATUS_VALUES,
                image_decision.authorized and translation_decision.authorized,
                *mutation_claim_parameters,
            ),
        ).rowcount
        > 0
    )
    if updated:
        if translation_decision.result is not None and row is not None:
            settle_translation_workspace(
                conn,
                require_strict_user_id(row.get("user_id")),
                task_id,
                TaskStatus(status),
                translation_decision.result,
            )
        if discovery_result is not None:
            conn.execute("DELETE FROM model_discovery_admissions WHERE task_id = ?", (task_id,))
        knowledge_updates: tuple[JSONDict, ...] = ()
        if terminal_notification is not None:
            knowledge_updates = terminal_notification(
                conn,
                row,
                fields,
                result,
                image_decision.submission_namespace,
                now,
                notification_max_per_user,
            )
        if interaction_mutation is not None:
            sync_apply_conversation_interaction_mutation(
                conn,
                fernets,
                task_id=task_id,
                mutation=interaction_mutation,
                created_at_ms=now,
            )
        sync_wake_conversation_input_for_terminal_interaction(
            conn,
            task_id=task_id,
            task_status=status,
            resolved_at_ms=now,
        )
        sync_finalize_orchestrator_queue_item(conn, task_id, status)
        sync_finalize_mutation_for_task(
            conn,
            task_id,
            status,
            result,
            completed_at_ms=now,
        )
        return UnifiedTaskFinalizationWriteResult(
            updated=True,
            current_status=status,
            completed_at_ms=now,
            committed_result=committed_result,
            knowledge_attachment_updates=knowledge_updates,
        )
    current = sync_fetch_one_as_dict(
        conn.execute(
            "SELECT status, completed_at_ms FROM unified_tasks WHERE task_id = ?",
            (task_id,),
        ),
    )
    current_status_value = current.get("status") if current is not None else None
    completed_at_value = current.get("completed_at_ms") if current is not None else None
    return UnifiedTaskFinalizationWriteResult(
        updated=False,
        current_status=(current_status_value if isinstance(current_status_value, str) else None),
        completed_at_ms=(completed_at_value if isinstance(completed_at_value, int) else None),
    )


def sync_interrupt_owned_task(
    connection: sqlite3.Connection,
    row: SQLiteRowDict,
    message: str,
    *,
    image_claim: ImageFinalizationClaim | None = None,
    translation_claim: TranslationFinalizationClaim | None = None,
) -> bool:
    task_id = row.get("task_id")
    if not isinstance(task_id, str):
        raise StateError("Task interruption requires its accepted identity.")
    cancelled = row.get("cancellation_requested_at_ms") is not None
    result = sync_commit_task_finalization(
        connection,
        (),
        task_id,
        TaskStatus.CANCELLED.value if cancelled else TaskStatus.FAILED.value,
        error_code=None if cancelled else 503,
        error_type=(
            None
            if cancelled
            else (
                "translation_failed"
                if translation_claim is not None
                else ErrorType.SERVICE_UNAVAILABLE.value
            )
        ),
        error_message=None if cancelled else message,
        public_error_message=None if cancelled else message,
        status_message=message,
        image_finalization=image_claim,
        translation_finalization=translation_claim,
        terminal_notification=None,
    )
    return result.updated
