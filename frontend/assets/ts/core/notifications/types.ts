/* SoAI - Shared frontend notifications public contracts [frontend/assets/ts/core/notifications/types.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

export type NotificationRecordType = 'info' | 'success' | 'warning' | 'error';

export type NotificationLinkType = 'url' | 'conversation' | 'automation_run';

export type NotificationTemplateId =
    | 'model_discovery_title'
    | 'model_discovery_completed_message'
    | 'model_discovery_partial_message'
    | 'model_discovery_failed_message'
    | 'model_pool_title'
    | 'model_pool_impaired_message'
    | 'model_pool_recovered_message'
    | 'storage_headroom_title'
    | 'storage_headroom_message'
    | 'storage_space_low_title'
    | 'storage_space_low_message'
    | 'gpu_startup_settings_disabled_title'
    | 'gpu_startup_settings_disabled_message'
    | 'mcp_server_unreachable_title'
    | 'mcp_server_unreachable_message'
    | 'backup_overdue_title'
    | 'backup_overdue_message'
    | 'tls_certificate_expiring_title'
    | 'tls_certificate_expiring_message'
    | 'soai_update_available_title'
    | 'soai_update_available_message'
    | 'account_credentials_changed_title'
    | 'account_credentials_changed_message'
    | 'account_role_changed_title'
    | 'account_administrator_granted_message'
    | 'account_administrator_removed_message'
    | 'gpu_temperature_title'
    | 'gpu_temperature_message'
    | 'knowledge_processing_title'
    | 'knowledge_processing_title_generic'
    | 'knowledge_indexed_message'
    | 'knowledge_partially_indexed_message'
    | 'knowledge_not_indexed_message'
    | 'openai_quota_approaching_title'
    | 'openai_quota_approaching_message'
    | 'people_title'
    | 'people_message'
    | 'studio_title'
    | 'studio_completed_message'
    | 'studio_failed_message'
    | 'studio_failed_message_generic'
    | 'model_download_title'
    | 'model_download_title_generic'
    | 'model_download_completed_message'
    | 'model_download_discovery_queued_message'
    | 'model_download_discovery_deferred_message'
    | 'model_download_failed_message'
    | 'model_download_failed_message_generic'
    | 'api_rate_limit_applied_message'
    | 'api_rate_limit_applied_title'
    | 'tool_approval_required_title'
    | 'tool_approval_required_message'
    | 'ask_user_required_title'
    | 'ask_user_required_message'
    | 'vault_secret_request_required_title'
    | 'vault_secret_request_required_message'
    | 'automation_completed_title'
    | 'automation_completed_message'
    | 'automation_completed_message_generic'
    | 'automation_completed_message_with_excerpt'
    | 'automation_completed_message_with_excerpt_generic'
    | 'automation_failed_title'
    | 'automation_failed_message'
    | 'automation_failed_message_generic'
    | 'automation_failed_message_with_status'
    | 'automation_failed_message_with_status_generic'
    | 'automation_stopped_title'
    | 'automation_stopped_message'
    | 'automation_stopped_message_generic'
    | 'backup_operation_failed_message'
    | 'backup_operation_failed_title'
    | 'mail_new_title'
    | 'openai_quota_exhausted_message'
    | 'openai_quota_exhausted_title'
    | 'mail_new_message'
    | 'mail_sync_failure_title'
    | 'mail_sync_failure_message'
    | 'messaging_account_degraded_title'
    | 'messaging_account_degraded_message'
    | 'messaging_account_recovered_title'
    | 'messaging_account_recovered_message'
    | 'calendar_invite_update_title'
    | 'calendar_invite_update_message'
    | 'calendar_reminder_due_title'
    | 'calendar_reminder_due_message'
    | 'calendar_reminder_missed_title'
    | 'calendar_reminder_missed_message'
    | 'calendar_sync_failure_title'
    | 'calendar_sync_failure_message'
    | 'low_disk_space_message'
    | 'low_disk_space_title'
    | 'security_login_throttle_title'
    | 'security_login_throttle_message'
    | 'plugin_backend_update_title'
    | 'plugin_backend_update_message'
    | 'plugin_circuit_breaker_tripped_title'
    | 'plugin_circuit_breaker_tripped_message';

type ParameterlessNotificationTemplateId =
    | 'model_discovery_title'
    | 'gpu_startup_settings_disabled_title'
    | 'gpu_startup_settings_disabled_message'
    | 'mcp_server_unreachable_title'
    | 'backup_overdue_title'
    | 'tls_certificate_expiring_title'
    | 'soai_update_available_title'
    | 'account_credentials_changed_title'
    | 'account_credentials_changed_message'
    | 'account_role_changed_title'
    | 'account_administrator_granted_message'
    | 'account_administrator_removed_message'
    | 'model_pool_impaired_message'
    | 'model_pool_recovered_message'
    | 'knowledge_processing_title_generic'
    | 'people_title'
    | 'people_message'
    | 'studio_title'
    | 'studio_completed_message'
    | 'studio_failed_message_generic'
    | 'model_download_title_generic'
    | 'model_download_completed_message'
    | 'model_download_discovery_queued_message'
    | 'model_download_discovery_deferred_message'
    | 'model_download_failed_message_generic'
    | 'tool_approval_required_title'
    | 'ask_user_required_title'
    | 'ask_user_required_message'
    | 'vault_secret_request_required_title'
    | 'vault_secret_request_required_message'
    | 'automation_completed_title'
    | 'automation_completed_message_generic'
    | 'automation_failed_title'
    | 'automation_failed_message_generic'
    | 'automation_stopped_title'
    | 'messaging_account_degraded_title'
    | 'messaging_account_recovered_title'
    | 'security_login_throttle_title'
    | 'plugin_backend_update_title'
    | 'plugin_circuit_breaker_tripped_title';

type NotificationTemplateText =
    | { textType: 'template'; template: ParameterlessNotificationTemplateId }
    | { textType: 'template'; template: 'model_discovery_completed_message'; parameters: { newModelCount: string } }
    | { textType: 'template'; template: 'model_discovery_partial_message'; parameters: { newModelCount: string; scopeCount: string } }
    | { textType: 'template'; template: 'model_discovery_failed_message'; parameters: { newModelCount: string; reason: string } }
    | { textType: 'template'; template: 'model_pool_title'; parameters: { poolLabel: string } }
    | { textType: 'template'; template: 'storage_headroom_title'; parameters: { storageLabel: string } }
    | { textType: 'template'; template: 'storage_headroom_message'; parameters: { availableBytes: string; toleranceBytes: string } }
    | { textType: 'template'; template: 'storage_space_low_title'; parameters: { storageLabel: string } }
    | { textType: 'template'; template: 'storage_space_low_message'; parameters: { availableBytes: string; totalBytes: string } }
    | { textType: 'template'; template: 'mcp_server_unreachable_message'; parameters: { serverLabels: string } }
    | { textType: 'template'; template: 'backup_overdue_message'; parameters: { lastSuccessAtMs: string } }
    | { textType: 'template'; template: 'tls_certificate_expiring_message'; parameters: { expiresAtMs: string } }
    | { textType: 'template'; template: 'soai_update_available_message'; parameters: { version: string } }
    | { textType: 'template'; template: 'gpu_temperature_title'; parameters: { deviceLabel: string } }
    | { textType: 'template'; template: 'gpu_temperature_message'; parameters: { temperatureCelsius: string } }
    | { textType: 'template'; template: 'knowledge_processing_title'; parameters: { attachmentLabel: string } }
    | { textType: 'template'; template: 'knowledge_indexed_message'; parameters: { indexedCount: string } }
    | { textType: 'template'; template: 'knowledge_partially_indexed_message'; parameters: { indexedCount: string; nonIndexedCount: string } }
    | { textType: 'template'; template: 'knowledge_not_indexed_message'; parameters: { nonIndexedCount: string } }
    | { textType: 'template'; template: 'openai_quota_approaching_title'; parameters: { keyLabel: string } }
    | { textType: 'template'; template: 'openai_quota_approaching_message'; parameters: { windowName: string; resetAtMs: string } }
    | { textType: 'template'; template: 'studio_failed_message'; parameters: { reason: string } }
    | { textType: 'template'; template: 'model_download_title'; parameters: { modelLabel: string } }
    | { textType: 'template'; template: 'model_download_failed_message'; parameters: { reason: string } }
    | { textType: 'template'; template: 'api_rate_limit_applied_message'; parameters: { scopeLabel: string; failureCount: string } }
    | { textType: 'template'; template: 'api_rate_limit_applied_title'; parameters: { scopeLabel: string } }
    | { textType: 'template'; template: 'tool_approval_required_message'; parameters: { toolName: string } }
    | { textType: 'template'; template: 'automation_completed_message'; parameters: { automationTitle: string } }
    | { textType: 'template'; template: 'automation_completed_message_with_excerpt'; parameters: { automationTitle: string; excerpt: string } }
    | { textType: 'template'; template: 'automation_completed_message_with_excerpt_generic'; parameters: { excerpt: string } }
    | { textType: 'template'; template: 'automation_failed_message'; parameters: { automationTitle: string } }
    | { textType: 'template'; template: 'automation_failed_message_with_status' | 'automation_stopped_message'; parameters: { automationTitle: string; statusMessage: string } }
    | { textType: 'template'; template: 'automation_failed_message_with_status_generic' | 'automation_stopped_message_generic'; parameters: { statusMessage: string } }
    | { textType: 'template'; template: 'backup_operation_failed_message'; parameters: { operationLabel: string; failureCount: string } }
    | { textType: 'template'; template: 'backup_operation_failed_title'; parameters: { operationLabel: string } }
    | { textType: 'template'; template: 'mail_new_title'; parameters: { accountLabel: string } }
    | { textType: 'template'; template: 'openai_quota_exhausted_message'; parameters: { keyLabel: string; windowLabel: string } }
    | { textType: 'template'; template: 'openai_quota_exhausted_title'; parameters: { keyLabel: string } }
    | { textType: 'template'; template: 'mail_new_message'; parameters: { from: string; subject: string } }
    | { textType: 'template'; template: 'mail_sync_failure_title'; parameters: { accountLabel: string } }
    | { textType: 'template'; template: 'mail_sync_failure_message'; parameters: { reason: string } }
    | { textType: 'template'; template: 'messaging_account_degraded_message'; parameters: { accountLabel: string; providerLabel: string } }
    | { textType: 'template'; template: 'messaging_account_recovered_message'; parameters: { accountLabel: string; providerLabel: string } }
    | { textType: 'template'; template: 'calendar_invite_update_title'; parameters: { accountLabel: string } }
    | { textType: 'template'; template: 'calendar_invite_update_message'; parameters: { summary: string; start: string } }
    | { textType: 'template'; template: 'calendar_reminder_due_title'; parameters: { accountLabel: string } }
    | { textType: 'template'; template: 'calendar_reminder_due_message'; parameters: { summary: string; start: string } }
    | { textType: 'template'; template: 'calendar_reminder_missed_title'; parameters: { accountLabel: string } }
    | { textType: 'template'; template: 'calendar_reminder_missed_message'; parameters: { summary: string; start: string } }
    | { textType: 'template'; template: 'calendar_sync_failure_title'; parameters: { accountLabel: string } }
    | { textType: 'template'; template: 'calendar_sync_failure_message'; parameters: { reason: string } }
    | { textType: 'template'; template: 'low_disk_space_message'; parameters: { operationLabel: string; deficit: string } }
    | { textType: 'template'; template: 'low_disk_space_title'; parameters: { operationLabel: string } }
    | { textType: 'template'; template: 'security_login_throttle_message'; parameters: { attemptCount: string; windowMinutes: string } }
    | { textType: 'template'; template: 'plugin_backend_update_message'; parameters: { pluginName: string } }
    | { textType: 'template'; template: 'plugin_circuit_breaker_tripped_message'; parameters: { pluginName: string } };

export type NotificationText = NotificationTemplateText | { textType: 'text'; text: string };

export interface NotificationLink {
    linkType: NotificationLinkType;
    value: string;
}

export interface NotificationRecord {
    id: string;
    userId: number;
    createdAtMs: number;
    type: NotificationRecordType;
    title: NotificationText;
    message: NotificationText;
    source: string | null;
    link: NotificationLink | null;
    readAtMs: number | null;
}

export interface NotificationCursor {
    createdAtMs: number;
    id: string;
}

export interface NotificationsListResponse {
    notifications: NotificationRecord[];
    totalCount: number;
    unreadCount: number;
    nextCursor: NotificationCursor | null;
}
