"""SoAI - Atomic Studio terminal notification writes [backend/database/repositories/tasks/studio_notifications.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3

from core.errors.exceptions import StateError
from core.media.image_outcome_fields import decode_image_failure
from core.notifications.notification_source_visibility import STUDIO_NOTIFICATION_SOURCE
from core.notifications.studio_outcomes import build_studio_terminal_notification
from core.serialization.json_parsing import parse_json_dict
from core.tasks.enums import TaskStatus
from core.tasks.status_policy import ACTIVE_TASK_STATUS_VALUES, active_task_status_placeholders
from core.tasks.task_public_fields import TaskTerminalFields
from core.users.preferences import STUDIO_NOTIFICATIONS_ENABLED
from core.users.user_id import is_strict_user_id
from database.core.query_execution import sync_fetch_one_as_dict
from database.core.sqlite_numbers import (
    coerce_optional_int_from_sqlite_row,
    coerce_optional_str_from_sqlite_row,
    coerce_required_nonempty_str_from_sqlite_row,
)
from database.core.sqlite_values import SQLiteRowDict
from database.repositories.users.notification_recipients import sync_can_receive_notification
from database.repositories.users.notifications_sync_creation import sync_create_notification_record
from database.repositories.users.user_preference_mutations import sync_read_user_preferences

__all__ = ("sync_notify_studio_delivery", "sync_notify_studio_image_terminal")


def _notifications_enabled(connection: sqlite3.Connection, user_id: int) -> bool:
    try:
        preferences = sync_read_user_preferences(connection, user_id)
    except StateError:
        return False
    settings = preferences.get("settings") if preferences is not None else None
    return (
        isinstance(settings, dict)
        and settings.get(STUDIO_NOTIFICATIONS_ENABLED) is True
        and sync_can_receive_notification(user_id, connection, STUDIO_NOTIFICATION_SOURCE)
    )


def sync_notify_studio_delivery(
    connection: sqlite3.Connection, parent_id: str, now_ms: int, max_per_user: int = 1000
) -> None:
    parent = sync_fetch_one_as_dict(
        connection.execute(
            """SELECT user_id, status, error_code, error_type, status_message,
                      error_message, public_error_message FROM unified_tasks
               WHERE task_id = ? AND status IN ('completed', 'failed')
                 AND json_extract(metadata, '$.studio_submission.namespace') = 'studio'""",
            (parent_id,),
        )
    )
    if parent is None:
        return
    user_id = parent["user_id"]
    if not is_strict_user_id(user_id) or not _notifications_enabled(connection, user_id):
        return
    receipt = sync_fetch_one_as_dict(
        connection.execute(
            f"""SELECT follow_up.state, follow_up.error, child.status, child.error_code,
                       child.error_type, child.status_message, child.error_message,
                       child.public_error_message
                FROM studio_follow_up_upscales AS follow_up
                LEFT JOIN unified_tasks AS child ON child.task_id = follow_up.child_task_id
                     AND child.user_id = ?
                WHERE follow_up.task_id = ?
                  AND (follow_up.state != 'admitted' OR child.status IS NOT 'completed')
                ORDER BY CASE
                    WHEN follow_up.state = 'pending'
                         OR child.status IN ({active_task_status_placeholders()}) THEN 0
                    WHEN follow_up.state = 'failed' OR child.status = 'failed' THEN 1
                    ELSE 2
                END, follow_up.output_index
                LIMIT 1""",
            (user_id, parent_id, *ACTIVE_TASK_STATUS_VALUES),
        )
    )
    if receipt is not None and (
        receipt["state"] == "pending" or receipt["status"] in ACTIVE_TASK_STATUS_VALUES
    ):
        return
    status = TaskStatus(coerce_required_nonempty_str_from_sqlite_row(parent, "status"))
    source = parent
    if status is TaskStatus.COMPLETED and receipt is not None:
        if receipt["state"] != "failed" and receipt["status"] != TaskStatus.FAILED.value:
            return
        status, source = TaskStatus.FAILED, receipt
    public_message = coerce_optional_str_from_sqlite_row(source, "public_error_message")
    if receipt is not None and source is receipt and receipt["state"] == "failed":
        error = coerce_required_nonempty_str_from_sqlite_row(receipt, "error")
        public_message = decode_image_failure(
            parse_json_dict(error, reject_duplicate_keys=True)
        ).message
    fields = TaskTerminalFields(
        status=status,
        error_code=coerce_optional_int_from_sqlite_row(source, "error_code"),
        error_type=coerce_optional_str_from_sqlite_row(source, "error_type"),
        status_message=coerce_optional_str_from_sqlite_row(source, "status_message"),
        error_message=coerce_optional_str_from_sqlite_row(source, "error_message"),
        public_error_message=public_message,
    )
    notification = build_studio_terminal_notification(
        task_id=parent_id,
        user_id=user_id,
        terminal_fields=fields,
        created_at_ms=now_ms,
    )
    if notification is not None:
        sync_create_notification_record(connection, notification, max_per_user)


def sync_notify_studio_image_terminal(
    connection: sqlite3.Connection,
    row: SQLiteRowDict,
    namespace: str,
    now_ms: int,
    max_per_user: int,
) -> None:
    if namespace == "studio":
        task_id = coerce_required_nonempty_str_from_sqlite_row(row, "task_id")
        sync_notify_studio_delivery(connection, task_id, now_ms, max_per_user)
    elif namespace == "studio_follow_up":
        parent = sync_fetch_one_as_dict(
            connection.execute(
                """SELECT follow_up.task_id FROM studio_follow_up_upscales AS follow_up
                   JOIN unified_tasks AS parent ON parent.task_id = follow_up.task_id
                   WHERE follow_up.child_task_id = ? AND parent.user_id = ?""",
                (row["task_id"], row["user_id"]),
            )
        )
        if parent is not None:
            task_id = coerce_required_nonempty_str_from_sqlite_row(parent, "task_id")
            sync_notify_studio_delivery(connection, task_id, now_ms, max_per_user)
