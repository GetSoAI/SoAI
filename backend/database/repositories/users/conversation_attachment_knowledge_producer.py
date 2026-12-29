"""SoAI - Knowledge attachment producer completion ownership [backend/database/repositories/users/conversation_attachment_knowledge_producer.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3

from core.attachments.knowledge_attachment_states import (
    KNOWLEDGE_ACTIVE_ATTACHMENT_STATES,
    knowledge_attachment_submission_is_pending,
)
from core.attachments.knowledge_attachment_statuses import KNOWLEDGE_ACTIVE_PROCESSING_STATES
from core.errors.exceptions import StateError
from core.tasks.enums import TaskStatus
from core.timing.epoch import epoch_ms
from core.types.json import JSONDict
from core.validation.strings import coerce_optional_trimmed_str
from database.core.query_execution import sync_fetch_all_as_dicts
from database.core.sqlite_row_scalars import (
    require_sqlite_row_int,
    require_sqlite_row_non_empty_str,
)
from database.repositories.users.conversation_attachment_knowledge_activity import (
    sync_knowledge_attachment_has_active_items,
)
from database.repositories.users.conversation_attachment_knowledge_counts import (
    terminal_processing_state_from_counts,
)
from database.repositories.users.conversation_attachment_knowledge_lookup import (
    fetch_knowledge_attachment_by_id,
)
from database.repositories.users.conversation_attachment_rows import format_knowledge_attachment_row
from database.repositories.users.conversation_knowledge_extraction import KNOWLEDGE_SUMMARY_COLUMNS
from database.repositories.users.knowledge_notifications import (
    sync_notify_knowledge_attachment_terminal,
)

__all__ = (
    "sync_finalize_knowledge_attachment_producer",
    "sync_complete_knowledge_attachment_submission",
)


def sync_finalize_knowledge_attachment_producer(
    connection: sqlite3.Connection,
    task_id: str,
    task_status: str,
    now_ms: int,
) -> tuple[JSONDict, ...]:
    if task_status not in {
        TaskStatus.COMPLETED.value,
        TaskStatus.FAILED.value,
        TaskStatus.CANCELLED.value,
    }:
        raise StateError("Knowledge producer completion requires a terminal task.")
    rows = sync_fetch_all_as_dicts(
        connection.execute(
            f"SELECT {KNOWLEDGE_SUMMARY_COLUMNS} FROM webui_conversation_knowledge_attachments WHERE task_id = ?",
            (task_id,),
        )
    )
    updates: list[JSONDict] = []
    for row in rows:
        summary = format_knowledge_attachment_row(row)
        if summary is None or summary.get("state") not in KNOWLEDGE_ACTIVE_ATTACHMENT_STATES:
            continue
        if (
            summary.get("source_type") == "linked_knowledge"
            or summary.get("operation_type") == "removed"
        ):
            continue
        previous = summary.get("processing_state")
        if previous not in KNOWLEDGE_ACTIVE_PROCESSING_STATES:
            continue
        attachment_id = require_sqlite_row_non_empty_str(
            summary, "knowledge_attachment_id", label="Knowledge producer"
        )
        if sync_knowledge_attachment_has_active_items(
            connection,
            conv_id=require_sqlite_row_non_empty_str(
                summary, "conv_id", label="Knowledge producer"
            ),
            user_id=require_sqlite_row_int(summary, "user_id", label="Knowledge producer"),
            knowledge_attachment_id=attachment_id,
        ):
            continue
        counts = summary.get("status_counts")
        if not isinstance(counts, dict):
            raise StateError("Knowledge producer status counts are invalid.")
        terminal_state = (
            "cancelled"
            if previous == "cancelling" or task_status == TaskStatus.CANCELLED.value
            else terminal_processing_state_from_counts(counts) or "error"
        )
        _write_producer_summary(connection, summary, terminal_state, now_ms, now_ms)
        updated = fetch_knowledge_attachment_by_id(
            connection,
            conv_id=require_sqlite_row_non_empty_str(
                summary, "conv_id", label="Knowledge producer"
            ),
            user_id=require_sqlite_row_int(summary, "user_id", label="Knowledge producer"),
            knowledge_attachment_id=attachment_id,
        )
        if updated is None:
            raise StateError("Finalized knowledge attachment is missing.")
        updates.append(updated)
    return tuple(updates)


def _write_producer_summary(
    connection: sqlite3.Connection,
    summary: JSONDict,
    processing_state: str,
    finalized_at_ms: int | None,
    now_ms: int,
) -> None:
    updated = connection.execute(
        """UPDATE webui_conversation_knowledge_attachments
        SET processing_state = ?, finalized_at_ms = ?, updated_at_ms = ?,
            attachment_revision = attachment_revision + 1
        WHERE id = ? AND task_id IS ? AND attachment_revision = ? AND processing_state = ?""",
        (
            processing_state,
            finalized_at_ms,
            now_ms,
            require_sqlite_row_non_empty_str(
                summary, "knowledge_attachment_id", label="Knowledge producer"
            ),
            coerce_optional_trimmed_str(summary.get("task_id")),
            require_sqlite_row_int(summary, "attachment_revision", label="Knowledge producer"),
            coerce_optional_trimmed_str(summary.get("processing_state")),
        ),
    )
    if updated.rowcount != 1:
        raise StateError("Knowledge attachment changed during producer completion.")


def sync_complete_knowledge_attachment_submission(
    connection: sqlite3.Connection,
    conv_id: str,
    user_id: int,
    attachment_id: str,
    cancelled: bool,
    max_per_user: int,
) -> JSONDict | None:
    summary = fetch_knowledge_attachment_by_id(
        connection, conv_id=conv_id, user_id=user_id, knowledge_attachment_id=attachment_id
    )
    if (
        summary is None
        or summary.get("state") not in KNOWLEDGE_ACTIVE_ATTACHMENT_STATES
        or not knowledge_attachment_submission_is_pending(
            task_id=summary.get("task_id"),
            processing_state=summary.get("processing_state"),
            operation_type=summary.get("operation_type"),
        )
    ):
        return summary
    active = sync_knowledge_attachment_has_active_items(
        connection, conv_id=conv_id, user_id=user_id, knowledge_attachment_id=attachment_id
    )
    counts = summary.get("status_counts")
    if not isinstance(counts, dict):
        raise StateError("Knowledge producer status counts are invalid.")
    next_state = (
        ("cancelling" if active else "cancelled")
        if cancelled
        else "running" if active else terminal_processing_state_from_counts(counts) or "error"
    )
    now_ms = epoch_ms()
    _write_producer_summary(connection, summary, next_state, None if active else now_ms, now_ms)
    if not active and not cancelled:
        sync_notify_knowledge_attachment_terminal(connection, attachment_id, now_ms, max_per_user)
    return fetch_knowledge_attachment_by_id(
        connection, conv_id=conv_id, user_id=user_id, knowledge_attachment_id=attachment_id
    )
