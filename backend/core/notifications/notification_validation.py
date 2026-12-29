"""SoAI - Notification template parameters and SQL contract validation [backend/core/notifications/notification_validation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.errors.exceptions import StateError
from core.notifications.notification_contracts import (
    NOTIFICATION_TEMPLATE_SQL_VALUES,
    NOTIFICATION_TEXT_TYPE_SQL_VALUES,
    NotificationTemplateId,
)

__all__ = ("validate_notifications_sql_contract", "resolve_notification_template_required_params")


def validate_notifications_sql_contract() -> None:
    template_values = {item.value for item in NotificationTemplateId}
    sql_values = set(NOTIFICATION_TEMPLATE_SQL_VALUES)
    if template_values != sql_values:
        raise StateError("Notification template SQL contract is invalid.")
    text_type_values = set(NOTIFICATION_TEXT_TYPE_SQL_VALUES)
    if text_type_values != {"text", "template"}:
        raise StateError("Notification text_type SQL contract is invalid.")
    for template_id in NotificationTemplateId:
        resolve_notification_template_required_params(template_id)


def resolve_notification_template_required_params(
    template: NotificationTemplateId,
) -> frozenset[str]:
    match template:
        case NotificationTemplateId.MODEL_DISCOVERY_TITLE:
            return frozenset()
        case NotificationTemplateId.MODEL_DISCOVERY_COMPLETED_MESSAGE:
            return frozenset({"newModelCount"})
        case NotificationTemplateId.MODEL_DISCOVERY_PARTIAL_MESSAGE:
            return frozenset({"newModelCount", "scopeCount"})
        case NotificationTemplateId.MODEL_DISCOVERY_FAILED_MESSAGE:
            return frozenset({"newModelCount", "reason"})
        case NotificationTemplateId.STUDIO_FAILED_MESSAGE:
            return frozenset({"reason"})
        case (
            NotificationTemplateId.PEOPLE_TITLE
            | NotificationTemplateId.PEOPLE_MESSAGE
            | NotificationTemplateId.STUDIO_TITLE
            | NotificationTemplateId.STUDIO_COMPLETED_MESSAGE
            | NotificationTemplateId.STUDIO_FAILED_MESSAGE_GENERIC
        ):
            return frozenset()
        case NotificationTemplateId.KNOWLEDGE_NOT_INDEXED_MESSAGE:
            return frozenset({"nonIndexedCount"})
        case NotificationTemplateId.KNOWLEDGE_PARTIALLY_INDEXED_MESSAGE:
            return frozenset({"indexedCount", "nonIndexedCount"})
        case NotificationTemplateId.KNOWLEDGE_INDEXED_MESSAGE:
            return frozenset({"indexedCount"})
        case NotificationTemplateId.MODEL_POOL_TITLE:
            return frozenset({"poolLabel"})
        case (
            NotificationTemplateId.MODEL_POOL_IMPAIRED_MESSAGE
            | NotificationTemplateId.MODEL_POOL_RECOVERED_MESSAGE
        ):
            return frozenset()
        case NotificationTemplateId.STORAGE_HEADROOM_TITLE:
            return frozenset({"storageLabel"})
        case NotificationTemplateId.STORAGE_HEADROOM_MESSAGE:
            return frozenset({"availableBytes", "toleranceBytes"})
        case NotificationTemplateId.STORAGE_SPACE_LOW_TITLE:
            return frozenset({"storageLabel"})
        case NotificationTemplateId.STORAGE_SPACE_LOW_MESSAGE:
            return frozenset({"availableBytes", "totalBytes"})
        case NotificationTemplateId.MCP_SERVER_UNREACHABLE_MESSAGE:
            return frozenset({"serverLabels"})
        case NotificationTemplateId.BACKUP_OVERDUE_MESSAGE:
            return frozenset({"lastSuccessAtMs"})
        case NotificationTemplateId.TLS_CERTIFICATE_EXPIRING_MESSAGE:
            return frozenset({"expiresAtMs"})
        case NotificationTemplateId.SOAI_UPDATE_AVAILABLE_MESSAGE:
            return frozenset({"version"})
        case (
            NotificationTemplateId.GPU_STARTUP_SETTINGS_DISABLED_TITLE
            | NotificationTemplateId.GPU_STARTUP_SETTINGS_DISABLED_MESSAGE
            | NotificationTemplateId.MCP_SERVER_UNREACHABLE_TITLE
            | NotificationTemplateId.BACKUP_OVERDUE_TITLE
            | NotificationTemplateId.TLS_CERTIFICATE_EXPIRING_TITLE
            | NotificationTemplateId.SOAI_UPDATE_AVAILABLE_TITLE
            | NotificationTemplateId.ACCOUNT_CREDENTIALS_CHANGED_TITLE
            | NotificationTemplateId.ACCOUNT_CREDENTIALS_CHANGED_MESSAGE
            | NotificationTemplateId.ACCOUNT_ROLE_CHANGED_TITLE
            | NotificationTemplateId.ACCOUNT_ADMINISTRATOR_GRANTED_MESSAGE
            | NotificationTemplateId.ACCOUNT_ADMINISTRATOR_REMOVED_MESSAGE
        ):
            return frozenset()
        case NotificationTemplateId.GPU_TEMPERATURE_TITLE:
            return frozenset({"deviceLabel"})
        case NotificationTemplateId.GPU_TEMPERATURE_MESSAGE:
            return frozenset({"temperatureCelsius"})
        case NotificationTemplateId.KNOWLEDGE_PROCESSING_TITLE_GENERIC:
            return frozenset()
        case NotificationTemplateId.KNOWLEDGE_PROCESSING_TITLE:
            return frozenset({"attachmentLabel"})
        case NotificationTemplateId.OPENAI_QUOTA_APPROACHING_TITLE:
            return frozenset({"keyLabel"})
        case NotificationTemplateId.OPENAI_QUOTA_APPROACHING_MESSAGE:
            return frozenset({"windowName", "resetAtMs"})
        case NotificationTemplateId.MODEL_DOWNLOAD_FAILED_MESSAGE_GENERIC:
            return frozenset()
        case NotificationTemplateId.MODEL_DOWNLOAD_FAILED_MESSAGE:
            return frozenset({"reason"})
        case NotificationTemplateId.MODEL_DOWNLOAD_DISCOVERY_DEFERRED_MESSAGE:
            return frozenset()
        case NotificationTemplateId.MODEL_DOWNLOAD_DISCOVERY_QUEUED_MESSAGE:
            return frozenset()
        case NotificationTemplateId.MODEL_DOWNLOAD_COMPLETED_MESSAGE:
            return frozenset()
        case NotificationTemplateId.MODEL_DOWNLOAD_TITLE_GENERIC:
            return frozenset()
        case NotificationTemplateId.MODEL_DOWNLOAD_TITLE:
            return frozenset({"modelLabel"})
        case NotificationTemplateId.OPENAI_QUOTA_EXHAUSTED_MESSAGE:
            return frozenset({"keyLabel", "windowLabel"})
        case NotificationTemplateId.OPENAI_QUOTA_EXHAUSTED_TITLE:
            return frozenset({"keyLabel"})
        case NotificationTemplateId.API_RATE_LIMIT_APPLIED_MESSAGE:
            return frozenset({"scopeLabel", "failureCount"})
        case NotificationTemplateId.API_RATE_LIMIT_APPLIED_TITLE:
            return frozenset({"scopeLabel"})
        case NotificationTemplateId.ASK_USER_REQUIRED_MESSAGE:
            return frozenset()
        case NotificationTemplateId.ASK_USER_REQUIRED_TITLE:
            return frozenset()
        case NotificationTemplateId.AUTOMATION_COMPLETED_MESSAGE:
            return frozenset({"automationTitle"})
        case NotificationTemplateId.AUTOMATION_COMPLETED_MESSAGE_GENERIC:
            return frozenset()
        case NotificationTemplateId.AUTOMATION_COMPLETED_MESSAGE_WITH_EXCERPT:
            return frozenset({"automationTitle", "excerpt"})
        case NotificationTemplateId.AUTOMATION_COMPLETED_MESSAGE_WITH_EXCERPT_GENERIC:
            return frozenset({"excerpt"})
        case NotificationTemplateId.AUTOMATION_COMPLETED_TITLE:
            return frozenset()
        case NotificationTemplateId.AUTOMATION_FAILED_MESSAGE:
            return frozenset({"automationTitle"})
        case NotificationTemplateId.AUTOMATION_FAILED_MESSAGE_GENERIC:
            return frozenset()
        case NotificationTemplateId.AUTOMATION_FAILED_MESSAGE_WITH_STATUS:
            return frozenset({"automationTitle", "statusMessage"})
        case NotificationTemplateId.AUTOMATION_FAILED_MESSAGE_WITH_STATUS_GENERIC:
            return frozenset({"statusMessage"})
        case NotificationTemplateId.AUTOMATION_FAILED_TITLE:
            return frozenset()
        case NotificationTemplateId.AUTOMATION_STOPPED_MESSAGE:
            return frozenset({"automationTitle", "statusMessage"})
        case NotificationTemplateId.AUTOMATION_STOPPED_MESSAGE_GENERIC:
            return frozenset({"statusMessage"})
        case NotificationTemplateId.AUTOMATION_STOPPED_TITLE:
            return frozenset()
        case NotificationTemplateId.BACKUP_OPERATION_FAILED_MESSAGE:
            return frozenset({"operationLabel", "failureCount"})
        case NotificationTemplateId.BACKUP_OPERATION_FAILED_TITLE:
            return frozenset({"operationLabel"})
        case NotificationTemplateId.CALENDAR_INVITE_UPDATE_MESSAGE:
            return frozenset({"summary", "start"})
        case NotificationTemplateId.CALENDAR_INVITE_UPDATE_TITLE:
            return frozenset({"accountLabel"})
        case NotificationTemplateId.CALENDAR_REMINDER_DUE_MESSAGE:
            return frozenset({"summary", "start"})
        case NotificationTemplateId.CALENDAR_REMINDER_DUE_TITLE:
            return frozenset({"accountLabel"})
        case NotificationTemplateId.CALENDAR_REMINDER_MISSED_MESSAGE:
            return frozenset({"summary", "start"})
        case NotificationTemplateId.CALENDAR_REMINDER_MISSED_TITLE:
            return frozenset({"accountLabel"})
        case NotificationTemplateId.CALENDAR_SYNC_FAILURE_MESSAGE:
            return frozenset({"reason"})
        case NotificationTemplateId.CALENDAR_SYNC_FAILURE_TITLE:
            return frozenset({"accountLabel"})
        case NotificationTemplateId.LOW_DISK_SPACE_MESSAGE:
            return frozenset({"operationLabel", "deficit"})
        case NotificationTemplateId.LOW_DISK_SPACE_TITLE:
            return frozenset({"operationLabel"})
        case NotificationTemplateId.MAIL_NEW_MESSAGE:
            return frozenset({"from", "subject"})
        case NotificationTemplateId.MAIL_NEW_TITLE:
            return frozenset({"accountLabel"})
        case NotificationTemplateId.MAIL_SYNC_FAILURE_MESSAGE:
            return frozenset({"reason"})
        case NotificationTemplateId.MAIL_SYNC_FAILURE_TITLE:
            return frozenset({"accountLabel"})
        case NotificationTemplateId.MESSAGING_ACCOUNT_DEGRADED_MESSAGE:
            return frozenset({"accountLabel", "providerLabel"})
        case NotificationTemplateId.MESSAGING_ACCOUNT_DEGRADED_TITLE:
            return frozenset()
        case NotificationTemplateId.MESSAGING_ACCOUNT_RECOVERED_MESSAGE:
            return frozenset({"accountLabel", "providerLabel"})
        case NotificationTemplateId.MESSAGING_ACCOUNT_RECOVERED_TITLE:
            return frozenset()
        case NotificationTemplateId.PLUGIN_BACKEND_UPDATE_MESSAGE:
            return frozenset({"pluginName"})
        case NotificationTemplateId.PLUGIN_BACKEND_UPDATE_TITLE:
            return frozenset()
        case NotificationTemplateId.PLUGIN_CIRCUIT_BREAKER_TRIPPED_MESSAGE:
            return frozenset({"pluginName"})
        case NotificationTemplateId.PLUGIN_CIRCUIT_BREAKER_TRIPPED_TITLE:
            return frozenset()
        case NotificationTemplateId.CREDENTIAL_REQUEST_REQUIRED_MESSAGE:
            return frozenset()
        case NotificationTemplateId.CREDENTIAL_REQUEST_REQUIRED_TITLE:
            return frozenset()
        case NotificationTemplateId.SECURITY_LOGIN_THROTTLE_MESSAGE:
            return frozenset({"attemptCount", "windowMinutes"})
        case NotificationTemplateId.SECURITY_LOGIN_THROTTLE_TITLE:
            return frozenset()
        case NotificationTemplateId.TOOL_APPROVAL_REQUIRED_MESSAGE:
            return frozenset({"toolName"})
        case NotificationTemplateId.TOOL_APPROVAL_REQUIRED_TITLE:
            return frozenset()
        case _:
            raise StateError("Notification template params SQL contract is invalid.")
