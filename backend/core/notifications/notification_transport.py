"""SoAI - Notification template negotiation for released WebUI clients [backend/core/notifications/notification_transport.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.notifications.notification_contracts import NotificationTemplateId
from core.notifications.notification_record_models import NotificationRecord
from core.notifications.notification_source_visibility import (
    PEOPLE_NOTIFICATION_SOURCE,
    resolve_notification_excluded_sources,
)
from core.notifications.notification_text_models import (
    NotificationTextPlain,
    NotificationTextTemplate,
    notification_text_from_plain,
    notification_text_from_template,
)
from core.state.access import AccessAction
from core.types.json import JSONValue


def notification_transport_exclusions(
    *, granted_actions: frozenset[AccessAction], accepted_templates: str | None
) -> frozenset[str]:
    excluded = resolve_notification_excluded_sources(granted_actions=granted_actions)
    if {
        NotificationTemplateId.PEOPLE_TITLE.value,
        NotificationTemplateId.PEOPLE_MESSAGE.value,
    } <= set((accepted_templates or "").split(",")):
        return excluded
    return excluded | {PEOPLE_NOTIFICATION_SOURCE}


__all__ = (
    "notification_transport_exclusions",
    "project_notification_record",
    "project_notification_text",
)


def project_notification_text(
    text: NotificationTextPlain | NotificationTextTemplate,
    accepted_templates: str | None,
) -> NotificationTextPlain | NotificationTextTemplate:
    if isinstance(text, NotificationTextPlain):
        return text
    supported = frozenset((accepted_templates or "").split(","))
    if text.template.value in supported:
        return text
    if text.template == NotificationTemplateId.MODEL_DISCOVERY_TITLE:
        return notification_text_from_plain("Model discovery")
    if text.template == NotificationTemplateId.MODEL_DISCOVERY_COMPLETED_MESSAGE:
        return notification_text_from_plain(
            f"Discovery finished. New models: {text.params['newModelCount']}."
        )
    if text.template == NotificationTemplateId.MODEL_DISCOVERY_PARTIAL_MESSAGE:
        return notification_text_from_plain(
            f"Discovery incomplete. New models: {text.params['newModelCount']}. Incomplete scopes: {text.params['scopeCount']}. Check Models and Plugins, then retry."
        )
    if text.template == NotificationTemplateId.MODEL_DISCOVERY_FAILED_MESSAGE:
        return notification_text_from_plain(
            f"Discovery failed: {text.params['reason']} New models: {text.params['newModelCount']}. Check Models and Plugins, then retry."
        )
    if text.template == NotificationTemplateId.STUDIO_TITLE:
        return notification_text_from_plain("Studio")
    if text.template == NotificationTemplateId.STUDIO_COMPLETED_MESSAGE:
        return notification_text_from_plain(
            "Image job completed. Open Studio to review saved outputs."
        )
    if text.template == NotificationTemplateId.STUDIO_FAILED_MESSAGE:
        return notification_text_from_plain(
            f"Image job failed: {text.params['reason']} Open Studio to review its outputs."
        )
    if text.template == NotificationTemplateId.STUDIO_FAILED_MESSAGE_GENERIC:
        return notification_text_from_plain("Image job failed. Open Studio to review its outputs.")
    if text.template == NotificationTemplateId.MODEL_POOL_TITLE:
        return notification_text_from_plain(f"Model pool: {text.params['poolLabel']}")
    if text.template == NotificationTemplateId.MODEL_POOL_IMPAIRED_MESSAGE:
        return notification_text_from_plain(
            "No operational member of this pool could serve the request. Check model availability and routing diagnostics before retrying."
        )
    if text.template == NotificationTemplateId.MODEL_POOL_RECOVERED_MESSAGE:
        return notification_text_from_plain("A subsequent execution through this pool succeeded.")
    if text.template == NotificationTemplateId.STORAGE_HEADROOM_TITLE:
        return notification_text_from_plain(
            f"Storage safety headroom: {text.params['storageLabel']}"
        )
    if text.template == NotificationTemplateId.STORAGE_HEADROOM_MESSAGE:
        return notification_text_from_plain(
            "Available space after reservations is below the configured safety headroom. Free space or release unused reservations before starting more work."
        )
    if text.template == NotificationTemplateId.STORAGE_SPACE_LOW_TITLE:
        return notification_text_from_plain(f"Low disk space: {text.params['storageLabel']}")
    if text.template == NotificationTemplateId.STORAGE_SPACE_LOW_MESSAGE:
        return notification_text_from_plain(
            "Free disk space is running low. Free up space before downloads, backups or saved work start to fail."
        )
    if text.template == NotificationTemplateId.GPU_STARTUP_SETTINGS_DISABLED_TITLE:
        return notification_text_from_plain("GPU startup settings disabled")
    if text.template == NotificationTemplateId.GPU_STARTUP_SETTINGS_DISABLED_MESSAGE:
        return notification_text_from_plain(
            "SoAI turned off automatic GPU settings after an unsafe shutdown. Review them on the Hardware page and apply them again."
        )
    if text.template == NotificationTemplateId.MCP_SERVER_UNREACHABLE_TITLE:
        return notification_text_from_plain("MCP server unreachable")
    if text.template == NotificationTemplateId.MCP_SERVER_UNREACHABLE_MESSAGE:
        return notification_text_from_plain(
            f"SoAI stopped reconnecting to: {text.params['serverLabels']}. Their tools are unavailable until you reconnect them."
        )
    if text.template == NotificationTemplateId.BACKUP_OVERDUE_TITLE:
        return notification_text_from_plain("Backups are overdue")
    if text.template == NotificationTemplateId.BACKUP_OVERDUE_MESSAGE:
        return notification_text_from_plain(
            "No scheduled backup has succeeded recently. Review the backup settings and free disk space."
        )
    if text.template == NotificationTemplateId.TLS_CERTIFICATE_EXPIRING_TITLE:
        return notification_text_from_plain("HTTPS certificate needs renewal")
    if text.template == NotificationTemplateId.TLS_CERTIFICATE_EXPIRING_MESSAGE:
        return notification_text_from_plain(
            "The configured HTTPS certificate is close to its expiry date. Replace it to keep secure connections working."
        )
    if text.template == NotificationTemplateId.SOAI_UPDATE_AVAILABLE_TITLE:
        return notification_text_from_plain("SoAI update available")
    if text.template == NotificationTemplateId.SOAI_UPDATE_AVAILABLE_MESSAGE:
        return notification_text_from_plain(
            f"SoAI {text.params['version']} is available. Open Updates to review it."
        )
    if text.template == NotificationTemplateId.ACCOUNT_CREDENTIALS_CHANGED_TITLE:
        return notification_text_from_plain("Your password was changed")
    if text.template == NotificationTemplateId.ACCOUNT_CREDENTIALS_CHANGED_MESSAGE:
        return notification_text_from_plain(
            "An administrator changed your password. If you did not expect this, contact your administrator."
        )
    if text.template == NotificationTemplateId.ACCOUNT_ROLE_CHANGED_TITLE:
        return notification_text_from_plain("Your account role was changed")
    if text.template == NotificationTemplateId.ACCOUNT_ADMINISTRATOR_GRANTED_MESSAGE:
        return notification_text_from_plain("You are now an administrator.")
    if text.template == NotificationTemplateId.ACCOUNT_ADMINISTRATOR_REMOVED_MESSAGE:
        return notification_text_from_plain("You are no longer an administrator.")
    if text.template == NotificationTemplateId.GPU_TEMPERATURE_TITLE:
        return notification_text_from_plain(f"GPU temperature alert: {text.params['deviceLabel']}")
    if text.template == NotificationTemplateId.GPU_TEMPERATURE_MESSAGE:
        return notification_text_from_plain(
            f"The GPU reached {text.params['temperatureCelsius']}°C. Check airflow and cooling."
        )
    if text.template == NotificationTemplateId.KNOWLEDGE_PROCESSING_TITLE_GENERIC:
        return notification_text_from_plain("Knowledge processing")
    if text.template == NotificationTemplateId.KNOWLEDGE_PROCESSING_TITLE:
        return notification_text_from_plain(
            f"Knowledge processing: {text.params['attachmentLabel']}"
        )
    if text.template == NotificationTemplateId.KNOWLEDGE_INDEXED_MESSAGE:
        return notification_text_from_plain(
            f"Ready to search. Indexed items: {text.params['indexedCount']}."
        )
    if text.template == NotificationTemplateId.KNOWLEDGE_PARTIALLY_INDEXED_MESSAGE:
        return notification_text_from_plain(
            f"Indexed: {text.params['indexedCount']}. Not indexed: {text.params['nonIndexedCount']}. Open the conversation for details."
        )
    if text.template == NotificationTemplateId.KNOWLEDGE_NOT_INDEXED_MESSAGE:
        return notification_text_from_plain(
            f"Nothing became searchable. Items not indexed: {text.params['nonIndexedCount']}. Open the conversation for details."
        )
    if text.template == NotificationTemplateId.OPENAI_QUOTA_APPROACHING_TITLE:
        return notification_text_from_plain(
            f"API quota approaching its limit: {text.params['keyLabel']}"
        )
    if text.template == NotificationTemplateId.OPENAI_QUOTA_APPROACHING_MESSAGE:
        return notification_text_from_plain(
            "The API quota is at least 90% used or reserved. Review the key's quota settings."
        )
    if text.template == NotificationTemplateId.MODEL_DOWNLOAD_TITLE_GENERIC:
        return notification_text_from_plain("Model download")
    if text.template == NotificationTemplateId.MODEL_DOWNLOAD_TITLE:
        return notification_text_from_plain(f"Model download: {text.params['modelLabel']}")
    if text.template == NotificationTemplateId.MODEL_DOWNLOAD_COMPLETED_MESSAGE:
        return notification_text_from_plain(
            "Download finished. Open Models to review availability."
        )
    if text.template == NotificationTemplateId.MODEL_DOWNLOAD_DISCOVERY_QUEUED_MESSAGE:
        return notification_text_from_plain("Download finished. Model discovery is queued.")
    if text.template == NotificationTemplateId.MODEL_DOWNLOAD_DISCOVERY_DEFERRED_MESSAGE:
        return notification_text_from_plain(
            "Download finished. Model discovery was deferred and will retry automatically."
        )
    if text.template == NotificationTemplateId.MODEL_DOWNLOAD_FAILED_MESSAGE:
        return notification_text_from_plain(
            f"Download failed: {text.params['reason']} Open Models to review the download and retry."
        )
    if text.template == NotificationTemplateId.MODEL_DOWNLOAD_FAILED_MESSAGE_GENERIC:
        return notification_text_from_plain(
            "Download failed. Open Models to review the download and retry."
        )
    if text.template == NotificationTemplateId.AUTOMATION_COMPLETED_MESSAGE_WITH_EXCERPT:
        return notification_text_from_template(
            NotificationTemplateId.AUTOMATION_COMPLETED_MESSAGE,
            {"automationTitle": text.params["automationTitle"]},
        )
    if text.template == NotificationTemplateId.AUTOMATION_COMPLETED_MESSAGE_WITH_EXCERPT_GENERIC:
        return notification_text_from_template(
            NotificationTemplateId.AUTOMATION_COMPLETED_MESSAGE_GENERIC
        )
    if text.template == NotificationTemplateId.AUTOMATION_STOPPED_TITLE:
        return notification_text_from_plain("Automation stopped")
    if text.template == NotificationTemplateId.AUTOMATION_STOPPED_MESSAGE:
        return notification_text_from_plain(
            f"Automation “{text.params['automationTitle']}” was stopped: {text.params['statusMessage']}"
        )
    if text.template == NotificationTemplateId.AUTOMATION_STOPPED_MESSAGE_GENERIC:
        return notification_text_from_plain(
            f"Automation was stopped: {text.params['statusMessage']}"
        )
    if text.template == NotificationTemplateId.PLUGIN_BACKEND_UPDATE_TITLE:
        return notification_text_from_plain("Backend update available")
    if text.template == NotificationTemplateId.PLUGIN_BACKEND_UPDATE_MESSAGE:
        return notification_text_from_plain(
            f"A backend update is available for {text.params['pluginName']}. Open Plugins to review it."
        )
    return text


def project_notification_record(
    record: NotificationRecord, accepted_templates: str | None
) -> NotificationRecord:
    updates: dict[str, JSONValue] = {
        "title": project_notification_text(record.title, accepted_templates).model_dump(
            mode="json"
        ),
        "message": project_notification_text(record.message, accepted_templates).model_dump(
            mode="json"
        ),
    }
    payload = record.model_dump(mode="json")
    payload.update(updates)
    return NotificationRecord.model_validate(payload)
