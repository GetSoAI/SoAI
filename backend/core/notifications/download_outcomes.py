"""SoAI - Model download terminal notification construction [backend/core/notifications/download_outcomes.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.notifications.admin_alert_identity import normalize_admin_alert_label
from core.notifications.notification_contracts import (
    NotificationLinkType,
    NotificationTemplateId,
    NotificationType,
)
from core.notifications.notification_record_models import NotificationLink, NotificationRecord
from core.notifications.notification_source_visibility import (
    MODEL_DOWNLOAD_NOTIFICATION_SOURCE,
)
from core.notifications.notification_text_models import notification_text_from_template
from core.security.public_text_redaction import sanitize_public_diagnostic_text
from core.tasks.enums import TaskStatus
from core.tasks.task_public_fields import TaskTerminalFields, resolve_public_task_terminal_fields

__all__ = ("MODEL_DOWNLOAD_NOTIFICATION_ID_PREFIX", "build_model_download_notification")

MODEL_DOWNLOAD_NOTIFICATION_ID_PREFIX = "notif_model_download_"


def build_model_download_notification(
    *,
    task_id: str,
    user_id: int,
    model_label: str | None,
    terminal_fields: TaskTerminalFields,
    discovery_status: str | None,
    created_at_ms: int,
) -> NotificationRecord | None:
    if terminal_fields.status not in {TaskStatus.COMPLETED, TaskStatus.FAILED}:
        return None
    if terminal_fields.status is TaskStatus.COMPLETED:
        notification_type = NotificationType.SUCCESS
        match discovery_status:
            case "queued":
                template = NotificationTemplateId.MODEL_DOWNLOAD_DISCOVERY_QUEUED_MESSAGE
            case "deferred":
                template = NotificationTemplateId.MODEL_DOWNLOAD_DISCOVERY_DEFERRED_MESSAGE
            case _:
                template = NotificationTemplateId.MODEL_DOWNLOAD_COMPLETED_MESSAGE
        message = notification_text_from_template(template)
    else:
        notification_type = NotificationType.ERROR
        fields = resolve_public_task_terminal_fields(terminal_fields)
        cause = sanitize_public_diagnostic_text(fields.error_message, max_length=240)
        message = (
            notification_text_from_template(
                NotificationTemplateId.MODEL_DOWNLOAD_FAILED_MESSAGE, {"reason": cause}
            )
            if cause is not None
            else notification_text_from_template(
                NotificationTemplateId.MODEL_DOWNLOAD_FAILED_MESSAGE_GENERIC
            )
        )
    label = normalize_admin_alert_label(model_label or "", "")
    return NotificationRecord(
        id=f"{MODEL_DOWNLOAD_NOTIFICATION_ID_PREFIX}{task_id}",
        user_id=user_id,
        created_at_ms=created_at_ms,
        type=notification_type,
        title=(
            notification_text_from_template(
                NotificationTemplateId.MODEL_DOWNLOAD_TITLE, {"modelLabel": label}
            )
            if label
            else notification_text_from_template(
                NotificationTemplateId.MODEL_DOWNLOAD_TITLE_GENERIC
            )
        ),
        message=message,
        source=MODEL_DOWNLOAD_NOTIFICATION_SOURCE,
        link=NotificationLink(link_type=NotificationLinkType.URL, value="models"),
    )
