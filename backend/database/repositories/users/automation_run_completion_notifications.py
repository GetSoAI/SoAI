"""SoAI - Automation run completion notification payloads [backend/database/repositories/users/automation_run_completion_notifications.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass

from core.errors.exceptions import StateError
from core.notifications.notification_contracts import (
    NotificationLinkType,
    NotificationTemplateId,
    NotificationType,
)
from core.notifications.notification_record_models import NotificationLink
from core.notifications.notification_text_models import (
    NotificationTextTemplate,
    notification_text_from_template,
)
from core.security.public_text_redaction import sanitize_public_diagnostic_text

__all__ = (
    "AutomationRunCompletionNotification",
    "build_automation_run_completion_notification",
)


@dataclass(frozen=True, slots=True)
class AutomationRunCompletionNotification:
    notification_type: NotificationType
    title: NotificationTextTemplate
    message: NotificationTextTemplate
    source: str
    link: NotificationLink


def _unfinished_run_text(
    automation_title: str, reason: str, *, stopped: bool
) -> tuple[NotificationTextTemplate, NotificationTextTemplate]:
    title = notification_text_from_template(
        NotificationTemplateId.AUTOMATION_STOPPED_TITLE
        if stopped
        else NotificationTemplateId.AUTOMATION_FAILED_TITLE
    )
    if stopped and not reason:
        return title, title
    if stopped:
        named, generic = (
            NotificationTemplateId.AUTOMATION_STOPPED_MESSAGE,
            NotificationTemplateId.AUTOMATION_STOPPED_MESSAGE_GENERIC,
        )
    elif reason:
        named, generic = (
            NotificationTemplateId.AUTOMATION_FAILED_MESSAGE_WITH_STATUS,
            NotificationTemplateId.AUTOMATION_FAILED_MESSAGE_WITH_STATUS_GENERIC,
        )
    else:
        named, generic = (
            NotificationTemplateId.AUTOMATION_FAILED_MESSAGE,
            NotificationTemplateId.AUTOMATION_FAILED_MESSAGE_GENERIC,
        )
    parameters = {"statusMessage": reason} if reason else {}
    if automation_title:
        return title, notification_text_from_template(
            named, {"automationTitle": automation_title, **parameters}
        )
    return title, notification_text_from_template(generic, parameters)


def build_automation_run_completion_notification(
    *,
    run_id: str,
    conv_id: str | None,
    automation_title: str | None,
    notification_type: NotificationType,
    status_message: str | None,
    result_excerpt: str | None = None,
) -> AutomationRunCompletionNotification:
    normalized_title = automation_title.strip() if automation_title is not None else ""
    if notification_type is NotificationType.SUCCESS:
        title = notification_text_from_template(NotificationTemplateId.AUTOMATION_COMPLETED_TITLE)
        if normalized_title:
            message = notification_text_from_template(
                NotificationTemplateId.AUTOMATION_COMPLETED_MESSAGE,
                {"automationTitle": normalized_title},
            )
        else:
            message = notification_text_from_template(
                NotificationTemplateId.AUTOMATION_COMPLETED_MESSAGE_GENERIC,
            )
        preview = sanitize_public_diagnostic_text(result_excerpt, max_length=240)
        if preview is not None:
            message = notification_text_from_template(
                (
                    NotificationTemplateId.AUTOMATION_COMPLETED_MESSAGE_WITH_EXCERPT
                    if normalized_title
                    else NotificationTemplateId.AUTOMATION_COMPLETED_MESSAGE_WITH_EXCERPT_GENERIC
                ),
                (
                    {"automationTitle": normalized_title, "excerpt": preview}
                    if normalized_title
                    else {"excerpt": preview}
                ),
            )
    elif notification_type in {NotificationType.ERROR, NotificationType.WARNING}:
        title, message = _unfinished_run_text(
            normalized_title,
            status_message.strip() if status_message is not None else "",
            stopped=notification_type is NotificationType.WARNING,
        )
    else:
        raise StateError("Automation completion notification type is invalid.")
    normalized_conv_id = conv_id.strip() if conv_id is not None else ""
    if normalized_conv_id:
        link = NotificationLink(
            link_type=NotificationLinkType.CONVERSATION,
            value=normalized_conv_id,
        )
    else:
        link = NotificationLink(
            link_type=NotificationLinkType.AUTOMATION_RUN,
            value=run_id.strip() or run_id,
        )
    return AutomationRunCompletionNotification(
        notification_type=notification_type,
        title=title,
        message=message,
        source="automation",
        link=link,
    )
