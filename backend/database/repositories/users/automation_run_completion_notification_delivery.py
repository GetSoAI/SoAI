"""SoAI - Atomic automation completion notices [backend/database/repositories/users/automation_run_completion_notification_delivery.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3

from core.errors.exceptions import StateError
from core.notifications.notification_contracts import NotificationType
from core.types.json import JSONDict
from core.users.user_id import is_strict_user_id
from database.repositories.users.automation_run_completion_notifications import (
    build_automation_run_completion_notification,
)
from database.repositories.users.notifications_creation_payloads import (
    build_notification_create_payload,
)
from database.repositories.users.notifications_sync_creation import sync_create_notification

__all__ = ("sync_create_automation_run_completion_notification",)


def sync_create_automation_run_completion_notification(
    connection: sqlite3.Connection,
    run_record: JSONDict,
    *,
    notification_type: NotificationType,
    status_message: str | None,
    created_at_ms: int,
    max_per_user: int,
) -> None:
    run_id = run_record.get("run_id")
    user_id = run_record.get("user_id")
    if not isinstance(run_id, str) or not run_id.strip() or not is_strict_user_id(user_id):
        raise StateError("Automation completion notification ownership is invalid.")
    conversation_id = run_record.get("conv_id")
    automation_title = run_record.get("title")
    result_excerpt = run_record.get("result_excerpt")
    notification = build_automation_run_completion_notification(
        run_id=run_id,
        conv_id=conversation_id if isinstance(conversation_id, str) else None,
        automation_title=automation_title if isinstance(automation_title, str) else None,
        notification_type=notification_type,
        status_message=status_message,
        result_excerpt=result_excerpt if isinstance(result_excerpt, str) else None,
    )
    payload = build_notification_create_payload(
        title=notification.title,
        message=notification.message,
        source=notification.source,
        link=notification.link,
        notification_id=f"notif_automation_run_{run_id}",
    )
    sync_create_notification(
        connection,
        payload.notification_id,
        user_id,
        notification.notification_type.value,
        payload.title,
        payload.message,
        payload.source,
        payload.link_json,
        created_at_ms,
        max_per_user,
    )
