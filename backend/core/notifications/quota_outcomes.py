"""SoAI - Approaching API quota policy and notification text [backend/core/notifications/quota_outcomes.py]"""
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
    APPROACHING_QUOTA_NOTIFICATION_SOURCE,
)
from core.notifications.notification_text_models import notification_text_from_template

__all__ = ("build_approaching_quota_notification",)


def build_approaching_quota_notification(
    *,
    notification_id: str,
    user_id: int,
    key_label: str,
    window_name: str,
    reset_at_ms: int,
    created_at_ms: int,
) -> NotificationRecord:
    return NotificationRecord(
        id=notification_id,
        user_id=user_id,
        created_at_ms=created_at_ms,
        type=NotificationType.WARNING,
        title=notification_text_from_template(
            NotificationTemplateId.OPENAI_QUOTA_APPROACHING_TITLE,
            {"keyLabel": normalize_admin_alert_label(key_label, "OpenAI API key")},
        ),
        message=notification_text_from_template(
            NotificationTemplateId.OPENAI_QUOTA_APPROACHING_MESSAGE,
            {"windowName": window_name, "resetAtMs": str(reset_at_ms)},
        ),
        source=APPROACHING_QUOTA_NOTIFICATION_SOURCE,
        link=NotificationLink(link_type=NotificationLinkType.URL, value="settings"),
    )
