"""SoAI - Knowledge processing terminal notice construction [backend/core/notifications/knowledge_outcomes.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.notifications.admin_alert_identity import (
    build_admin_alert_id,
    normalize_admin_alert_label,
)
from core.notifications.notification_contracts import (
    NotificationLinkType,
    NotificationTemplateId,
    NotificationType,
)
from core.notifications.notification_record_models import NotificationLink, NotificationRecord
from core.notifications.notification_source_visibility import (
    KNOWLEDGE_PROCESSING_NOTIFICATION_SOURCE,
)
from core.notifications.notification_text_models import notification_text_from_template

__all__ = ("build_knowledge_processing_notification",)


def build_knowledge_processing_notification(
    *,
    attachment_id: str,
    task_id: str | None,
    user_id: int,
    conversation_id: str,
    title: str,
    indexed_count: int,
    non_indexed_count: int,
    ready_for_search: bool,
    failed: bool,
    created_at_ms: int,
    reindexed: bool = False,
) -> NotificationRecord:
    if (indexed_count > 0 or reindexed) and non_indexed_count == 0 and ready_for_search:
        notification_type = NotificationType.SUCCESS
        message = notification_text_from_template(
            NotificationTemplateId.KNOWLEDGE_INDEXED_MESSAGE, {"indexedCount": str(indexed_count)}
        )
    elif indexed_count > 0:
        notification_type = NotificationType.WARNING
        message = notification_text_from_template(
            NotificationTemplateId.KNOWLEDGE_PARTIALLY_INDEXED_MESSAGE,
            {"indexedCount": str(indexed_count), "nonIndexedCount": str(non_indexed_count)},
        )
    else:
        notification_type = NotificationType.ERROR if failed else NotificationType.WARNING
        message = notification_text_from_template(
            NotificationTemplateId.KNOWLEDGE_NOT_INDEXED_MESSAGE,
            {"nonIndexedCount": str(non_indexed_count)},
        )
    label = normalize_admin_alert_label(title, "")
    return NotificationRecord(
        id=build_admin_alert_id("knowledge.processing", (attachment_id, task_id or attachment_id)),
        user_id=user_id,
        created_at_ms=created_at_ms,
        type=notification_type,
        title=(
            notification_text_from_template(
                NotificationTemplateId.KNOWLEDGE_PROCESSING_TITLE, {"attachmentLabel": label}
            )
            if label
            else notification_text_from_template(
                NotificationTemplateId.KNOWLEDGE_PROCESSING_TITLE_GENERIC
            )
        ),
        message=message,
        source=KNOWLEDGE_PROCESSING_NOTIFICATION_SOURCE,
        link=NotificationLink(link_type=NotificationLinkType.CONVERSATION, value=conversation_id),
    )
