"""SoAI - Transactional discovery completion notices [backend/database/repositories/tasks/discovery_notifications.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3

from core.notifications.discovery_outcomes import build_model_discovery_notification
from core.notifications.notification_source_visibility import MODEL_DISCOVERY_NOTIFICATION_SOURCE
from core.serialization.json_parsing import parse_json_dict
from core.tasks.enums import TaskStatus
from core.tasks.task_public_fields import TaskTerminalFields
from core.tasks.type_catalog import TASK_TYPE_MODEL_DISCOVERY
from database.core.sqlite_values import SQLiteRowDict
from database.repositories.users.notification_recipients import sync_can_receive_notification
from database.repositories.users.notifications_sync_creation import sync_create_notification_record

__all__ = ("sync_create_model_discovery_terminal_notifications",)


def sync_create_model_discovery_terminal_notifications(
    connection: sqlite3.Connection,
    row: SQLiteRowDict | None,
    fields: TaskTerminalFields,
    result: str | None,
    now_ms: int,
    max_per_user: int,
) -> None:
    if (
        row is None
        or row.get("task_type") != TASK_TYPE_MODEL_DISCOVERY
        or fields.status not in {TaskStatus.COMPLETED, TaskStatus.FAILED}
    ):
        return
    task_id, user_id = row.get("task_id"), row.get("user_id")
    if not isinstance(task_id, str) or not sync_can_receive_notification(
        user_id, connection, MODEL_DISCOVERY_NOTIFICATION_SOURCE
    ):
        return
    notice = build_model_discovery_notification(
        task_id=task_id,
        user_id=user_id,
        result=parse_json_dict(result) if result is not None else {},
        terminal_fields=fields,
        created_at_ms=now_ms,
    )
    sync_create_notification_record(connection, notice, max_per_user)
