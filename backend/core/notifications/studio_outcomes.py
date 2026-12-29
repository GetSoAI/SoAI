"""SoAI - Studio terminal notification construction [backend/core/notifications/studio_outcomes.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.notifications.notification_contracts import (
    NotificationLinkType,
    NotificationTemplateId,
    NotificationType,
)
from core.notifications.notification_record_models import NotificationLink, NotificationRecord
from core.notifications.notification_source_visibility import STUDIO_NOTIFICATION_SOURCE
from core.notifications.notification_text_models import notification_text_from_template
from core.security.public_text_redaction import sanitize_public_diagnostic_text
from core.tasks.enums import TaskStatus
from core.tasks.task_public_fields import TaskTerminalFields, resolve_public_task_terminal_fields

__all__ = ("STUDIO_NOTIFICATION_ID_PREFIX", "build_studio_terminal_notification")

STUDIO_NOTIFICATION_ID_PREFIX = "notif_studio_"


def build_studio_terminal_notification(
    *, task_id: str, user_id: int, terminal_fields: TaskTerminalFields, created_at_ms: int
) -> NotificationRecord | None:
    if terminal_fields.status not in {TaskStatus.COMPLETED, TaskStatus.FAILED}:
        return None
    if terminal_fields.status is TaskStatus.COMPLETED:
        message = notification_text_from_template(NotificationTemplateId.STUDIO_COMPLETED_MESSAGE)
    else:
        fields = resolve_public_task_terminal_fields(terminal_fields)
        reason = sanitize_public_diagnostic_text(fields.error_message, max_length=240)
        message = (
            notification_text_from_template(
                NotificationTemplateId.STUDIO_FAILED_MESSAGE, {"reason": reason}
            )
            if reason is not None
            else notification_text_from_template(
                NotificationTemplateId.STUDIO_FAILED_MESSAGE_GENERIC
            )
        )
    return NotificationRecord(
        id=f"{STUDIO_NOTIFICATION_ID_PREFIX}{task_id}",
        user_id=user_id,
        created_at_ms=created_at_ms,
        type=(
            NotificationType.SUCCESS
            if terminal_fields.status is TaskStatus.COMPLETED
            else NotificationType.ERROR
        ),
        title=notification_text_from_template(NotificationTemplateId.STUDIO_TITLE),
        message=message,
        source=STUDIO_NOTIFICATION_SOURCE,
        link=NotificationLink(link_type=NotificationLinkType.URL, value=f"studio?task={task_id}"),
    )
