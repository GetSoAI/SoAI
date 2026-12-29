"""SoAI - WebUI notification source visibility helpers [backend/core/notifications/notification_source_visibility.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.errors.exceptions import ValidationError
from core.state.access import AccessAction
from core.validation.strings import coerce_optional_trimmed_str

PLUGIN_BACKEND_UPDATE_NOTIFICATION_SOURCE = "plugins.backend_update"
PLUGIN_CIRCUIT_BREAKER_NOTIFICATION_SOURCE = "plugins.circuit_breaker"
SECURITY_LOGIN_NOTIFICATION_SOURCE = "security.login"
BACKUP_NOTIFICATION_SOURCE = "backup"
LOW_DISK_SPACE_NOTIFICATION_SOURCE = "storage.low_disk"
MESSAGING_ACCOUNT_HEALTH_NOTIFICATION_SOURCE = "messaging.account_health"
API_RATE_LIMIT_NOTIFICATION_SOURCE = "api.rate_limit"
OPENAI_QUOTA_NOTIFICATION_SOURCE = "openai.quota"
KNOWLEDGE_PROCESSING_NOTIFICATION_SOURCE = "knowledge.processing"
MODEL_DISCOVERY_NOTIFICATION_SOURCE = "models.discovery"
MODEL_DOWNLOAD_NOTIFICATION_SOURCE = "models.download"
STORAGE_HEADROOM_NOTIFICATION_SOURCE = "storage.headroom"
MODEL_POOL_NOTIFICATION_SOURCE = "models.pool_health"
APPROACHING_QUOTA_NOTIFICATION_SOURCE = "openai.quota_approaching"
PEOPLE_NOTIFICATION_SOURCE = "chat.people"
PEOPLE_NOTIFICATION_PREFIX = "notif_people_"
PEOPLE_ROUTE_PREFIX = "chat/people/"
STUDIO_NOTIFICATION_SOURCE = "studio.images"
GPU_TEMPERATURE_NOTIFICATION_SOURCE = "hardware.gpu_temperature"
GPU_STARTUP_NOTIFICATION_SOURCE = "hardware.gpu_startup"
MCP_SERVER_NOTIFICATION_SOURCE = "mcp.server_unreachable"
BACKUP_OVERDUE_NOTIFICATION_SOURCE = "backup.overdue"
TLS_CERTIFICATE_NOTIFICATION_SOURCE = "server.tls_certificate"
SOAI_UPDATE_NOTIFICATION_SOURCE = "software.update"
ACCOUNT_CHANGE_NOTIFICATION_SOURCE = "account.change"

__all__ = (
    "GPU_STARTUP_NOTIFICATION_SOURCE",
    "MCP_SERVER_NOTIFICATION_SOURCE",
    "BACKUP_OVERDUE_NOTIFICATION_SOURCE",
    "TLS_CERTIFICATE_NOTIFICATION_SOURCE",
    "SOAI_UPDATE_NOTIFICATION_SOURCE",
    "ACCOUNT_CHANGE_NOTIFICATION_SOURCE",
    "API_RATE_LIMIT_NOTIFICATION_SOURCE",
    "APPROACHING_QUOTA_NOTIFICATION_SOURCE",
    "BACKUP_NOTIFICATION_SOURCE",
    "GPU_TEMPERATURE_NOTIFICATION_SOURCE",
    "KNOWLEDGE_PROCESSING_NOTIFICATION_SOURCE",
    "LOW_DISK_SPACE_NOTIFICATION_SOURCE",
    "MESSAGING_ACCOUNT_HEALTH_NOTIFICATION_SOURCE",
    "MODEL_DOWNLOAD_NOTIFICATION_SOURCE",
    "MODEL_DISCOVERY_NOTIFICATION_SOURCE",
    "MODEL_POOL_NOTIFICATION_SOURCE",
    "OPENAI_QUOTA_NOTIFICATION_SOURCE",
    "PLUGIN_BACKEND_UPDATE_NOTIFICATION_SOURCE",
    "PLUGIN_CIRCUIT_BREAKER_NOTIFICATION_SOURCE",
    "SECURITY_LOGIN_NOTIFICATION_SOURCE",
    "STORAGE_HEADROOM_NOTIFICATION_SOURCE",
    "PEOPLE_NOTIFICATION_SOURCE",
    "PEOPLE_NOTIFICATION_PREFIX",
    "PEOPLE_ROUTE_PREFIX",
    "STUDIO_NOTIFICATION_SOURCE",
    "normalize_notification_excluded_sources",
    "notification_source_access_requirements",
    "notification_source_is_visible",
    "resolve_notification_excluded_sources",
)


def notification_source_access_requirements() -> tuple[tuple[str, frozenset[AccessAction]], ...]:
    return (
        (
            PEOPLE_NOTIFICATION_SOURCE,
            frozenset(
                {AccessAction.AUTH_COOKIE, AccessAction.PEOPLE_CHAT, AccessAction.NOTIFICATIONS}
            ),
        ),
        (
            STUDIO_NOTIFICATION_SOURCE,
            frozenset(
                {AccessAction.NOTIFICATIONS, AccessAction.OPENAI_API, AccessAction.MODEL_READ}
            ),
        ),
        (PLUGIN_CIRCUIT_BREAKER_NOTIFICATION_SOURCE, frozenset({AccessAction.PLUGIN_READ})),
        (
            KNOWLEDGE_PROCESSING_NOTIFICATION_SOURCE,
            frozenset({AccessAction.NOTIFICATIONS, AccessAction.RAG_USE}),
        ),
        (
            MODEL_DISCOVERY_NOTIFICATION_SOURCE,
            frozenset({AccessAction.NOTIFICATIONS, AccessAction.MODEL_READ}),
        ),
        (
            MODEL_DOWNLOAD_NOTIFICATION_SOURCE,
            frozenset({AccessAction.NOTIFICATIONS, AccessAction.MODEL_READ}),
        ),
        (
            STORAGE_HEADROOM_NOTIFICATION_SOURCE,
            frozenset({AccessAction.NOTIFICATIONS, AccessAction.HARDWARE_READ}),
        ),
        (
            GPU_TEMPERATURE_NOTIFICATION_SOURCE,
            frozenset({AccessAction.NOTIFICATIONS, AccessAction.HARDWARE_READ}),
        ),
        (
            GPU_STARTUP_NOTIFICATION_SOURCE,
            frozenset({AccessAction.NOTIFICATIONS, AccessAction.HW_GPU_TUNING}),
        ),
        (
            MCP_SERVER_NOTIFICATION_SOURCE,
            frozenset({AccessAction.NOTIFICATIONS, AccessAction.MCP_ADMIN}),
        ),
        (
            BACKUP_OVERDUE_NOTIFICATION_SOURCE,
            frozenset({AccessAction.NOTIFICATIONS, AccessAction.BACKUP_ADMIN}),
        ),
        (
            TLS_CERTIFICATE_NOTIFICATION_SOURCE,
            frozenset({AccessAction.NOTIFICATIONS, AccessAction.CONFIG_PATCH}),
        ),
        (
            SOAI_UPDATE_NOTIFICATION_SOURCE,
            frozenset({AccessAction.NOTIFICATIONS, AccessAction.SOFTWARE_UPDATE}),
        ),
        (
            MODEL_POOL_NOTIFICATION_SOURCE,
            frozenset(
                {
                    AccessAction.NOTIFICATIONS,
                    AccessAction.MODEL_READ,
                    AccessAction.MODEL_ROUTING_READ,
                }
            ),
        ),
        (
            APPROACHING_QUOTA_NOTIFICATION_SOURCE,
            frozenset({AccessAction.NOTIFICATIONS, AccessAction.OPENAI_API_ADMIN}),
        ),
    )


def resolve_notification_excluded_sources(
    *, granted_actions: frozenset[AccessAction]
) -> frozenset[str]:
    return frozenset(
        source
        for source, required_actions in notification_source_access_requirements()
        if not required_actions.issubset(granted_actions)
    )


def normalize_notification_excluded_sources(sources: frozenset[str]) -> tuple[str, ...]:
    normalized_sources: list[str] = []
    for source in sources:
        normalized = coerce_optional_trimmed_str(source)
        if normalized is None:
            raise ValidationError("excluded_sources contains an invalid source.")
        if normalized not in normalized_sources:
            normalized_sources.append(normalized)
    return tuple(normalized_sources)


def notification_source_is_visible(
    source: str | None,
    excluded_sources: frozenset[str],
) -> bool:
    normalized_source = coerce_optional_trimmed_str(source)
    if normalized_source is None:
        return True
    normalized_excluded_sources = normalize_notification_excluded_sources(excluded_sources)
    return normalized_source not in normalized_excluded_sources
