"""SoAI - WebUI notification contract enums and SQL constants [backend/core/notifications/notification_contracts.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from enum import Enum

__all__ = (
    "NOTIFICATION_TEMPLATE_SQL_VALUES",
    "NOTIFICATION_TEXT_TYPE_SQL_VALUES",
    "NOTIFICATION_TYPE_SQL_VALUES",
    "NotificationLinkType",
    "NotificationTemplateId",
    "NotificationType",
)

NOTIFICATION_TEXT_TYPE_SQL_VALUES: tuple[str, ...] = ("text", "template")
NOTIFICATION_TYPE_SQL_VALUES: tuple[str, ...] = ("info", "success", "warning", "error")


NOTIFICATION_TEMPLATE_SQL_VALUES: tuple[str, ...] = (
    "model_discovery_title",
    "model_discovery_completed_message",
    "model_discovery_partial_message",
    "model_discovery_failed_message",
    "people_title",
    "people_message",
    "studio_title",
    "studio_completed_message",
    "studio_failed_message",
    "studio_failed_message_generic",
    "model_pool_title",
    "model_pool_impaired_message",
    "model_pool_recovered_message",
    "storage_headroom_title",
    "storage_headroom_message",
    "storage_space_low_title",
    "storage_space_low_message",
    "gpu_startup_settings_disabled_title",
    "gpu_startup_settings_disabled_message",
    "mcp_server_unreachable_title",
    "mcp_server_unreachable_message",
    "backup_overdue_title",
    "backup_overdue_message",
    "tls_certificate_expiring_title",
    "tls_certificate_expiring_message",
    "soai_update_available_title",
    "soai_update_available_message",
    "account_credentials_changed_title",
    "account_credentials_changed_message",
    "account_role_changed_title",
    "account_administrator_granted_message",
    "account_administrator_removed_message",
    "gpu_temperature_title",
    "gpu_temperature_message",
    "knowledge_not_indexed_message",
    "knowledge_partially_indexed_message",
    "knowledge_indexed_message",
    "knowledge_processing_title",
    "knowledge_processing_title_generic",
    "openai_quota_approaching_title",
    "openai_quota_approaching_message",
    "model_download_failed_message_generic",
    "model_download_failed_message",
    "model_download_discovery_deferred_message",
    "model_download_discovery_queued_message",
    "model_download_completed_message",
    "model_download_title",
    "model_download_title_generic",
    "api_rate_limit_applied_message",
    "api_rate_limit_applied_title",
    "ask_user_required_message",
    "ask_user_required_title",
    "automation_completed_message",
    "automation_completed_message_generic",
    "automation_completed_message_with_excerpt",
    "automation_completed_message_with_excerpt_generic",
    "automation_completed_title",
    "automation_failed_message",
    "automation_failed_message_generic",
    "automation_failed_message_with_status",
    "automation_failed_message_with_status_generic",
    "automation_failed_title",
    "automation_stopped_message",
    "automation_stopped_message_generic",
    "automation_stopped_title",
    "backup_operation_failed_message",
    "backup_operation_failed_title",
    "calendar_invite_update_message",
    "calendar_invite_update_title",
    "calendar_reminder_due_message",
    "calendar_reminder_due_title",
    "calendar_reminder_missed_message",
    "calendar_reminder_missed_title",
    "calendar_sync_failure_message",
    "calendar_sync_failure_title",
    "low_disk_space_message",
    "low_disk_space_title",
    "mail_new_message",
    "mail_new_title",
    "openai_quota_exhausted_message",
    "openai_quota_exhausted_title",
    "mail_sync_failure_message",
    "mail_sync_failure_title",
    "messaging_account_degraded_message",
    "messaging_account_degraded_title",
    "messaging_account_recovered_message",
    "messaging_account_recovered_title",
    "plugin_backend_update_message",
    "plugin_backend_update_title",
    "plugin_circuit_breaker_tripped_message",
    "plugin_circuit_breaker_tripped_title",
    "vault_secret_request_required_message",
    "vault_secret_request_required_title",
    "security_login_throttle_message",
    "security_login_throttle_title",
    "tool_approval_required_message",
    "tool_approval_required_title",
)


class NotificationTemplateId(str, Enum):
    PEOPLE_TITLE = "people_title"
    PEOPLE_MESSAGE = "people_message"
    STUDIO_TITLE = "studio_title"
    STUDIO_COMPLETED_MESSAGE = "studio_completed_message"
    STUDIO_FAILED_MESSAGE = "studio_failed_message"
    STUDIO_FAILED_MESSAGE_GENERIC = "studio_failed_message_generic"
    MODEL_POOL_TITLE = "model_pool_title"
    MODEL_POOL_IMPAIRED_MESSAGE = "model_pool_impaired_message"
    MODEL_POOL_RECOVERED_MESSAGE = "model_pool_recovered_message"
    STORAGE_HEADROOM_TITLE = "storage_headroom_title"
    STORAGE_HEADROOM_MESSAGE = "storage_headroom_message"
    STORAGE_SPACE_LOW_TITLE = "storage_space_low_title"
    STORAGE_SPACE_LOW_MESSAGE = "storage_space_low_message"
    GPU_STARTUP_SETTINGS_DISABLED_TITLE = "gpu_startup_settings_disabled_title"
    GPU_STARTUP_SETTINGS_DISABLED_MESSAGE = "gpu_startup_settings_disabled_message"
    MCP_SERVER_UNREACHABLE_TITLE = "mcp_server_unreachable_title"
    MCP_SERVER_UNREACHABLE_MESSAGE = "mcp_server_unreachable_message"
    BACKUP_OVERDUE_TITLE = "backup_overdue_title"
    BACKUP_OVERDUE_MESSAGE = "backup_overdue_message"
    TLS_CERTIFICATE_EXPIRING_TITLE = "tls_certificate_expiring_title"
    TLS_CERTIFICATE_EXPIRING_MESSAGE = "tls_certificate_expiring_message"
    SOAI_UPDATE_AVAILABLE_TITLE = "soai_update_available_title"
    SOAI_UPDATE_AVAILABLE_MESSAGE = "soai_update_available_message"
    ACCOUNT_CREDENTIALS_CHANGED_TITLE = "account_credentials_changed_title"
    ACCOUNT_CREDENTIALS_CHANGED_MESSAGE = "account_credentials_changed_message"
    ACCOUNT_ROLE_CHANGED_TITLE = "account_role_changed_title"
    ACCOUNT_ADMINISTRATOR_GRANTED_MESSAGE = "account_administrator_granted_message"
    ACCOUNT_ADMINISTRATOR_REMOVED_MESSAGE = "account_administrator_removed_message"
    GPU_TEMPERATURE_TITLE = "gpu_temperature_title"
    GPU_TEMPERATURE_MESSAGE = "gpu_temperature_message"
    KNOWLEDGE_NOT_INDEXED_MESSAGE = "knowledge_not_indexed_message"
    KNOWLEDGE_PARTIALLY_INDEXED_MESSAGE = "knowledge_partially_indexed_message"
    KNOWLEDGE_INDEXED_MESSAGE = "knowledge_indexed_message"
    KNOWLEDGE_PROCESSING_TITLE = "knowledge_processing_title"
    KNOWLEDGE_PROCESSING_TITLE_GENERIC = "knowledge_processing_title_generic"
    OPENAI_QUOTA_APPROACHING_TITLE = "openai_quota_approaching_title"
    OPENAI_QUOTA_APPROACHING_MESSAGE = "openai_quota_approaching_message"
    MODEL_DISCOVERY_TITLE = "model_discovery_title"
    MODEL_DISCOVERY_COMPLETED_MESSAGE = "model_discovery_completed_message"
    MODEL_DISCOVERY_PARTIAL_MESSAGE = "model_discovery_partial_message"
    MODEL_DISCOVERY_FAILED_MESSAGE = "model_discovery_failed_message"
    MODEL_DOWNLOAD_FAILED_MESSAGE_GENERIC = "model_download_failed_message_generic"
    MODEL_DOWNLOAD_FAILED_MESSAGE = "model_download_failed_message"
    MODEL_DOWNLOAD_DISCOVERY_DEFERRED_MESSAGE = "model_download_discovery_deferred_message"
    MODEL_DOWNLOAD_DISCOVERY_QUEUED_MESSAGE = "model_download_discovery_queued_message"
    MODEL_DOWNLOAD_COMPLETED_MESSAGE = "model_download_completed_message"
    MODEL_DOWNLOAD_TITLE = "model_download_title"
    MODEL_DOWNLOAD_TITLE_GENERIC = "model_download_title_generic"
    API_RATE_LIMIT_APPLIED_MESSAGE = "api_rate_limit_applied_message"
    API_RATE_LIMIT_APPLIED_TITLE = "api_rate_limit_applied_title"
    ASK_USER_REQUIRED_MESSAGE = "ask_user_required_message"
    ASK_USER_REQUIRED_TITLE = "ask_user_required_title"
    AUTOMATION_COMPLETED_MESSAGE = "automation_completed_message"
    AUTOMATION_COMPLETED_MESSAGE_GENERIC = "automation_completed_message_generic"
    AUTOMATION_COMPLETED_MESSAGE_WITH_EXCERPT = "automation_completed_message_with_excerpt"
    AUTOMATION_COMPLETED_MESSAGE_WITH_EXCERPT_GENERIC = (
        "automation_completed_message_with_excerpt_generic"
    )
    AUTOMATION_COMPLETED_TITLE = "automation_completed_title"
    AUTOMATION_FAILED_MESSAGE = "automation_failed_message"
    AUTOMATION_FAILED_MESSAGE_GENERIC = "automation_failed_message_generic"
    AUTOMATION_FAILED_MESSAGE_WITH_STATUS = "automation_failed_message_with_status"
    AUTOMATION_FAILED_MESSAGE_WITH_STATUS_GENERIC = "automation_failed_message_with_status_generic"
    AUTOMATION_FAILED_TITLE = "automation_failed_title"
    AUTOMATION_STOPPED_MESSAGE = "automation_stopped_message"
    AUTOMATION_STOPPED_MESSAGE_GENERIC = "automation_stopped_message_generic"
    AUTOMATION_STOPPED_TITLE = "automation_stopped_title"
    BACKUP_OPERATION_FAILED_MESSAGE = "backup_operation_failed_message"
    BACKUP_OPERATION_FAILED_TITLE = "backup_operation_failed_title"
    CALENDAR_INVITE_UPDATE_MESSAGE = "calendar_invite_update_message"
    CALENDAR_INVITE_UPDATE_TITLE = "calendar_invite_update_title"
    CALENDAR_REMINDER_DUE_MESSAGE = "calendar_reminder_due_message"
    CALENDAR_REMINDER_DUE_TITLE = "calendar_reminder_due_title"
    CALENDAR_REMINDER_MISSED_MESSAGE = "calendar_reminder_missed_message"
    CALENDAR_REMINDER_MISSED_TITLE = "calendar_reminder_missed_title"
    CALENDAR_SYNC_FAILURE_MESSAGE = "calendar_sync_failure_message"
    CALENDAR_SYNC_FAILURE_TITLE = "calendar_sync_failure_title"
    LOW_DISK_SPACE_MESSAGE = "low_disk_space_message"
    LOW_DISK_SPACE_TITLE = "low_disk_space_title"
    MAIL_NEW_MESSAGE = "mail_new_message"
    MAIL_NEW_TITLE = "mail_new_title"
    OPENAI_QUOTA_EXHAUSTED_MESSAGE = "openai_quota_exhausted_message"
    OPENAI_QUOTA_EXHAUSTED_TITLE = "openai_quota_exhausted_title"
    MAIL_SYNC_FAILURE_MESSAGE = "mail_sync_failure_message"
    MAIL_SYNC_FAILURE_TITLE = "mail_sync_failure_title"
    MESSAGING_ACCOUNT_DEGRADED_MESSAGE = "messaging_account_degraded_message"
    MESSAGING_ACCOUNT_DEGRADED_TITLE = "messaging_account_degraded_title"
    MESSAGING_ACCOUNT_RECOVERED_MESSAGE = "messaging_account_recovered_message"
    MESSAGING_ACCOUNT_RECOVERED_TITLE = "messaging_account_recovered_title"
    PLUGIN_BACKEND_UPDATE_MESSAGE = "plugin_backend_update_message"
    PLUGIN_BACKEND_UPDATE_TITLE = "plugin_backend_update_title"
    PLUGIN_CIRCUIT_BREAKER_TRIPPED_MESSAGE = "plugin_circuit_breaker_tripped_message"
    PLUGIN_CIRCUIT_BREAKER_TRIPPED_TITLE = "plugin_circuit_breaker_tripped_title"
    CREDENTIAL_REQUEST_REQUIRED_MESSAGE = "vault_secret_request_required_message"
    CREDENTIAL_REQUEST_REQUIRED_TITLE = "vault_secret_request_required_title"
    SECURITY_LOGIN_THROTTLE_MESSAGE = "security_login_throttle_message"
    SECURITY_LOGIN_THROTTLE_TITLE = "security_login_throttle_title"
    TOOL_APPROVAL_REQUIRED_MESSAGE = "tool_approval_required_message"
    TOOL_APPROVAL_REQUIRED_TITLE = "tool_approval_required_title"


class NotificationType(str, Enum):
    INFO = "info"
    SUCCESS = "success"
    WARNING = "warning"
    ERROR = "error"


class NotificationLinkType(str, Enum):
    URL = "url"
    CONVERSATION = "conversation"
    AUTOMATION_RUN = "automation_run"
