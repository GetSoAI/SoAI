"""SoAI - Transactional knowledge processing outcomes [backend/database/repositories/users/knowledge_notifications.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3

from core.attachments.knowledge_attachment_states import KNOWLEDGE_ACTIVE_ATTACHMENT_STATES
from core.errors.exceptions import StateError
from core.notifications.knowledge_outcomes import build_knowledge_processing_notification
from core.notifications.notification_source_visibility import (
    KNOWLEDGE_PROCESSING_NOTIFICATION_SOURCE,
)
from core.serialization.json_parsing import parse_json_dict
from core.tasks.enums import TaskStatus
from core.tasks.status_policy import ACTIVE_TASK_STATUS_VALUES
from core.tasks.type_catalog import TASK_TYPE_RAG_REINDEX
from core.types.json import JSONDict
from core.validation.strict_numbers import require_non_negative_int_strict
from database.core.query_execution import sync_fetch_all_as_dicts, sync_fetch_one_as_dict
from database.core.sqlite_row_scalars import (
    require_sqlite_row_int,
    require_sqlite_row_non_empty_str,
)
from database.repositories.users.conversation_attachment_knowledge_activity import (
    sync_knowledge_attachment_has_active_items,
    sync_knowledge_attachment_producer_status,
)
from database.repositories.users.conversation_attachment_knowledge_readiness import (
    knowledge_attachment_has_finalized_timestamp,
    knowledge_attachment_processing_state_ready,
)
from database.repositories.users.conversation_attachment_rows import format_knowledge_attachment_row
from database.repositories.users.conversation_knowledge_extraction import KNOWLEDGE_SUMMARY_COLUMNS
from database.repositories.users.notification_recipients import (
    sync_list_notification_recipient_user_ids,
)
from database.repositories.users.notifications_sync_creation import sync_create_notification_record

__all__ = ("sync_notify_knowledge_attachment_terminal", "sync_notify_knowledge_task_terminal")


def _notify_summary(
    connection: sqlite3.Connection,
    summary: JSONDict | None,
    created_at_ms: int,
    max_per_user: int,
) -> None:
    if summary is None or summary.get("state") not in KNOWLEDGE_ACTIVE_ATTACHMENT_STATES:
        return
    if (
        summary.get("source_type") == "linked_knowledge"
        or summary.get("operation_type") == "removed"
    ):
        return
    processing_state = summary.get("processing_state")
    if processing_state in {"cancelled", "cancelling"}:
        return
    task_id = summary.get("task_id")
    producer_status = sync_knowledge_attachment_producer_status(
        connection, task_id if isinstance(task_id, str) else None
    )
    if (
        producer_status in ACTIVE_TASK_STATUS_VALUES
        or producer_status == TaskStatus.CANCELLED.value
    ):
        return
    user_id = require_sqlite_row_int(summary, "user_id", label="Knowledge notification")
    conversation_id = require_sqlite_row_non_empty_str(
        summary, "conv_id", label="Knowledge notification"
    )
    attachment_id = require_sqlite_row_non_empty_str(
        summary, "knowledge_attachment_id", label="Knowledge notification"
    )
    if sync_knowledge_attachment_has_active_items(
        connection, conv_id=conversation_id, user_id=user_id, knowledge_attachment_id=attachment_id
    ):
        return
    counts = summary.get("status_counts")
    if not isinstance(counts, dict):
        raise StateError("Knowledge notification status counts are invalid.")
    indexed_count = require_non_negative_int_strict(
        counts.get("completed", 0), error_message="Knowledge indexed count is invalid."
    )
    total_count = require_sqlite_row_int(summary, "total_count", label="Knowledge notification")
    if indexed_count > total_count:
        raise StateError("Knowledge indexed count exceeds its item count.")
    if processing_state not in {"ready", "error"}:
        return
    reindexed = (
        summary.get("source_type") == "reindex"
        and summary.get("operation_type") == "reindexed"
        and processing_state == "ready"
        and producer_status == TaskStatus.COMPLETED.value
    )
    if reindexed:
        producer = sync_fetch_one_as_dict(
            connection.execute(
                "SELECT task_type, result FROM unified_tasks WHERE task_id = ?", (task_id,)
            )
        )
        if producer is None or producer.get("task_type") != TASK_TYPE_RAG_REINDEX:
            raise StateError("Knowledge reindex notification requires its reindex producer.")
        result = parse_json_dict(
            require_sqlite_row_non_empty_str(producer, "result", label="Knowledge reindex"),
            field="Knowledge reindex result",
        )
        indexed_count = require_non_negative_int_strict(
            result.get("document_count"),
            error_message="Knowledge reindex document count is invalid.",
        )
        total_count = indexed_count
    if user_id not in sync_list_notification_recipient_user_ids(
        connection, KNOWLEDGE_PROCESSING_NOTIFICATION_SOURCE
    ):
        return
    title = summary.get("title")
    notification = build_knowledge_processing_notification(
        attachment_id=attachment_id,
        task_id=task_id if isinstance(task_id, str) else None,
        user_id=user_id,
        conversation_id=conversation_id,
        title=title if isinstance(title, str) else "",
        indexed_count=indexed_count,
        non_indexed_count=total_count - indexed_count,
        ready_for_search=knowledge_attachment_processing_state_ready(processing_state)
        and knowledge_attachment_has_finalized_timestamp(summary),
        failed=processing_state == "error",
        reindexed=reindexed,
        created_at_ms=created_at_ms,
    )
    sync_create_notification_record(connection, notification, max_per_user)


def sync_notify_knowledge_attachment_terminal(
    connection: sqlite3.Connection,
    attachment_id: str,
    created_at_ms: int,
    max_per_user: int,
) -> None:
    row = sync_fetch_one_as_dict(
        connection.execute(
            f"SELECT {KNOWLEDGE_SUMMARY_COLUMNS} FROM webui_conversation_knowledge_attachments WHERE id = ?",
            (attachment_id,),
        )
    )
    _notify_summary(connection, format_knowledge_attachment_row(row), created_at_ms, max_per_user)


def sync_notify_knowledge_task_terminal(
    connection: sqlite3.Connection,
    task_id: str,
    created_at_ms: int,
    max_per_user: int,
) -> None:
    rows = sync_fetch_all_as_dicts(
        connection.execute(
            f"SELECT {KNOWLEDGE_SUMMARY_COLUMNS} FROM webui_conversation_knowledge_attachments WHERE task_id = ?",
            (task_id,),
        )
    )
    for row in rows:
        _notify_summary(
            connection, format_knowledge_attachment_row(row), created_at_ms, max_per_user
        )
