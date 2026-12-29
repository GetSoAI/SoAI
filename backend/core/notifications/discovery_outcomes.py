"""SoAI - Model discovery terminal notifications [backend/core/notifications/discovery_outcomes.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.models.discovery_result import discovery_admitted_ids
from core.notifications.notification_contracts import (
    NotificationLinkType,
    NotificationTemplateId,
    NotificationType,
)
from core.notifications.notification_record_models import NotificationLink, NotificationRecord
from core.notifications.notification_source_visibility import MODEL_DISCOVERY_NOTIFICATION_SOURCE
from core.notifications.notification_text_models import notification_text_from_template
from core.security.public_text_redaction import sanitize_public_diagnostic_text
from core.tasks.enums import TaskStatus
from core.tasks.task_public_fields import TaskTerminalFields, resolve_public_task_terminal_fields
from core.types.json import JSONDict
from core.validation.strict_numbers import require_non_negative_int_strict

__all__ = ("build_model_discovery_notification",)


def build_model_discovery_notification(
    *,
    task_id: str,
    user_id: int,
    result: JSONDict,
    terminal_fields: TaskTerminalFields,
    created_at_ms: int,
) -> NotificationRecord:
    failed = terminal_fields.status is TaskStatus.FAILED
    new_model_count = str(len(discovery_admitted_ids(result)))
    incomplete = require_non_negative_int_strict(
        result.get("incomplete_scope_count", 0),
        error_message="Discovery incomplete scope count is invalid.",
    )
    notification_type = NotificationType.SUCCESS
    template = NotificationTemplateId.MODEL_DISCOVERY_COMPLETED_MESSAGE
    params = {"newModelCount": new_model_count}
    if incomplete or failed:
        notification_type = NotificationType.ERROR if failed else NotificationType.WARNING
        template = NotificationTemplateId.MODEL_DISCOVERY_PARTIAL_MESSAGE
        params["scopeCount"] = str(max(1, incomplete))
    if failed:
        fields = resolve_public_task_terminal_fields(terminal_fields)
        cause = sanitize_public_diagnostic_text(fields.error_message, max_length=240)
        if cause:
            template = NotificationTemplateId.MODEL_DISCOVERY_FAILED_MESSAGE
            params = {"newModelCount": new_model_count, "reason": cause}
    return NotificationRecord(
        id=f"notif_model_discovery_{task_id}_{user_id}",
        user_id=user_id,
        created_at_ms=created_at_ms,
        type=notification_type,
        title=notification_text_from_template(NotificationTemplateId.MODEL_DISCOVERY_TITLE),
        message=notification_text_from_template(template, params),
        source=MODEL_DISCOVERY_NOTIFICATION_SOURCE,
        link=NotificationLink(link_type=NotificationLinkType.URL, value="models"),
    )
