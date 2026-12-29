"""SoAI - Accepted model download terminal notices [backend/database/repositories/tasks/download_notifications.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3

from core.notifications.download_outcomes import build_model_download_notification
from core.notifications.notification_source_visibility import (
    MODEL_DOWNLOAD_NOTIFICATION_SOURCE,
)
from core.serialization.json_parsing import parse_json_dict
from core.tasks.enums import TaskStatus
from core.tasks.task_public_fields import TaskTerminalFields
from core.tasks.type_catalog import TASK_TYPE_MODEL_DOWNLOAD
from core.users.user_id import is_strict_user_id
from database.core.sqlite_values import SQLiteRowDict
from database.repositories.users.notification_recipients import (
    sync_list_notification_recipient_user_ids,
)
from database.repositories.users.notifications_sync_creation import sync_create_notification_record

__all__ = ("sync_create_model_download_terminal_notification",)


def sync_create_model_download_terminal_notification(
    connection: sqlite3.Connection,
    task_row: SQLiteRowDict | None,
    *,
    terminal_fields: TaskTerminalFields,
    result: str | None,
    created_at_ms: int,
    max_per_user: int,
) -> None:
    if task_row is None or task_row.get("task_type") != TASK_TYPE_MODEL_DOWNLOAD:
        return
    if terminal_fields.status not in {TaskStatus.COMPLETED, TaskStatus.FAILED}:
        return
    user_id = task_row.get("user_id")
    if not is_strict_user_id(user_id) or user_id not in sync_list_notification_recipient_user_ids(
        connection, MODEL_DOWNLOAD_NOTIFICATION_SOURCE
    ):
        return
    task_id = task_row.get("task_id")
    if not isinstance(task_id, str):
        return
    raw_metadata = task_row.get("metadata")
    metadata = parse_json_dict(raw_metadata) if isinstance(raw_metadata, str) else {}
    model_label = metadata.get("model_id")
    result_fields = parse_json_dict(result) if result is not None else {}
    discovery_status = result_fields.get("discovery_status")
    notification = build_model_download_notification(
        task_id=task_id,
        user_id=user_id,
        model_label=model_label if isinstance(model_label, str) else None,
        terminal_fields=terminal_fields,
        discovery_status=discovery_status if isinstance(discovery_status, str) else None,
        created_at_ms=created_at_ms,
    )
    if notification is None:
        return
    sync_create_notification_record(connection, notification, max_per_user)
