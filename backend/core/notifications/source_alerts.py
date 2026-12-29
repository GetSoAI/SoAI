"""SoAI - Permission-scoped operational alert builders [backend/core/notifications/source_alerts.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass, field

from core.notifications.admin_alert_identity import (
    build_admin_alert_id,
    normalize_admin_alert_label,
)
from core.notifications.notification_contracts import NotificationTemplateId, NotificationType
from core.notifications.notification_source_visibility import (
    BACKUP_OVERDUE_NOTIFICATION_SOURCE,
    GPU_STARTUP_NOTIFICATION_SOURCE,
    MCP_SERVER_NOTIFICATION_SOURCE,
    SOAI_UPDATE_NOTIFICATION_SOURCE,
    TLS_CERTIFICATE_NOTIFICATION_SOURCE,
)

__all__ = (
    "SourceAlert",
    "build_backup_overdue_alert",
    "build_gpu_startup_disabled_alert",
    "build_mcp_servers_unreachable_alert",
    "build_soai_update_alert",
    "build_tls_certificate_alert",
)

MCP_SERVER_REPEAT_SECONDS = 86_400


@dataclass(frozen=True, slots=True)
class SourceAlert:
    alert_ids: tuple[str, ...]
    notification_type: NotificationType
    title_template: NotificationTemplateId
    message_template: NotificationTemplateId
    source: str
    link_url: str
    message_params: dict[str, str] = field(default_factory=dict[str, str])
    repeat_after_seconds: int | None = None


def build_gpu_startup_disabled_alert(event_id: str) -> SourceAlert:
    return SourceAlert(
        alert_ids=(build_admin_alert_id(GPU_STARTUP_NOTIFICATION_SOURCE, (event_id,)),),
        notification_type=NotificationType.WARNING,
        title_template=NotificationTemplateId.GPU_STARTUP_SETTINGS_DISABLED_TITLE,
        message_template=NotificationTemplateId.GPU_STARTUP_SETTINGS_DISABLED_MESSAGE,
        source=GPU_STARTUP_NOTIFICATION_SOURCE,
        link_url="hardware",
    )


def build_mcp_servers_unreachable_alert(server_names: dict[str, str]) -> SourceAlert:
    return SourceAlert(
        alert_ids=tuple(
            build_admin_alert_id(MCP_SERVER_NOTIFICATION_SOURCE, (server_id,))
            for server_id in server_names
        ),
        notification_type=NotificationType.WARNING,
        title_template=NotificationTemplateId.MCP_SERVER_UNREACHABLE_TITLE,
        message_template=NotificationTemplateId.MCP_SERVER_UNREACHABLE_MESSAGE,
        message_params={
            "serverLabels": normalize_admin_alert_label(
                ", ".join(sorted(server_names.values())), "MCP"
            )
        },
        source=MCP_SERVER_NOTIFICATION_SOURCE,
        link_url="settings?tab=mcp",
        repeat_after_seconds=MCP_SERVER_REPEAT_SECONDS,
    )


def build_backup_overdue_alert(last_success_at_ms: int) -> SourceAlert:
    last_success = str(last_success_at_ms)
    return SourceAlert(
        alert_ids=(build_admin_alert_id(BACKUP_OVERDUE_NOTIFICATION_SOURCE, (last_success,)),),
        notification_type=NotificationType.WARNING,
        title_template=NotificationTemplateId.BACKUP_OVERDUE_TITLE,
        message_template=NotificationTemplateId.BACKUP_OVERDUE_MESSAGE,
        message_params={"lastSuccessAtMs": last_success},
        source=BACKUP_OVERDUE_NOTIFICATION_SOURCE,
        link_url="settings?tab=backup",
    )


def build_tls_certificate_alert(
    *, fingerprint: str, expires_at_ms: int, threshold_days: int
) -> SourceAlert:
    return SourceAlert(
        alert_ids=(
            build_admin_alert_id(
                TLS_CERTIFICATE_NOTIFICATION_SOURCE, (fingerprint, str(threshold_days))
            ),
        ),
        notification_type=NotificationType.WARNING,
        title_template=NotificationTemplateId.TLS_CERTIFICATE_EXPIRING_TITLE,
        message_template=NotificationTemplateId.TLS_CERTIFICATE_EXPIRING_MESSAGE,
        message_params={"expiresAtMs": str(expires_at_ms)},
        source=TLS_CERTIFICATE_NOTIFICATION_SOURCE,
        link_url="settings?tab=advanced-server",
    )


def build_soai_update_alert(version: str) -> SourceAlert:
    return SourceAlert(
        alert_ids=(build_admin_alert_id(SOAI_UPDATE_NOTIFICATION_SOURCE, (version,)),),
        notification_type=NotificationType.INFO,
        title_template=NotificationTemplateId.SOAI_UPDATE_AVAILABLE_TITLE,
        message_template=NotificationTemplateId.SOAI_UPDATE_AVAILABLE_MESSAGE,
        message_params={"version": version},
        source=SOAI_UPDATE_NOTIFICATION_SOURCE,
        link_url="updates",
    )
