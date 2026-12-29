/* SoAI - Shared frontend notifications boundary contracts [frontend/assets/ts/core/notifications/contracts.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { hasOwn } from '@core/typeGuards.ts';
import type { NotificationTemplateId } from '@core/notifications/types.ts';

const NOTIFICATION_TEMPLATE_REQUIRED_PARAMETER_KEYS: { readonly [K in NotificationTemplateId]: readonly string[] } = {
    'storage_headroom_title': ['storageLabel'],
    'storage_headroom_message': ['availableBytes', 'toleranceBytes'],
    'storage_space_low_title': ['storageLabel'],
    'storage_space_low_message': ['availableBytes', 'totalBytes'],
    'gpu_startup_settings_disabled_title': [],
    'gpu_startup_settings_disabled_message': [],
    'mcp_server_unreachable_title': [],
    'mcp_server_unreachable_message': ['serverLabels'],
    'backup_overdue_title': [],
    'backup_overdue_message': ['lastSuccessAtMs'],
    'tls_certificate_expiring_title': [],
    'tls_certificate_expiring_message': ['expiresAtMs'],
    'soai_update_available_title': [],
    'soai_update_available_message': ['version'],
    'account_credentials_changed_title': [],
    'account_credentials_changed_message': [],
    'account_role_changed_title': [],
    'account_administrator_granted_message': [],
    'account_administrator_removed_message': [],
    'model_pool_title': ['poolLabel'],
    'model_pool_impaired_message': [],
    'model_pool_recovered_message': [],
    'gpu_temperature_title': ['deviceLabel'],
    'gpu_temperature_message': ['temperatureCelsius'],
    'knowledge_processing_title_generic': [],
    'knowledge_processing_title': ['attachmentLabel'],
    'knowledge_indexed_message': ['indexedCount'],
    'knowledge_partially_indexed_message': ['indexedCount', 'nonIndexedCount'],
    'knowledge_not_indexed_message': ['nonIndexedCount'],
    'openai_quota_approaching_title': ['keyLabel'],
    'openai_quota_approaching_message': ['windowName', 'resetAtMs'],
    'model_discovery_title': [],
    'model_discovery_completed_message': ['newModelCount'],
    'model_discovery_partial_message': ['newModelCount', 'scopeCount'],
    'model_discovery_failed_message': ['newModelCount', 'reason'],
    'people_title': [],
    'people_message': [],
    'studio_title': [],
    'studio_completed_message': [],
    'studio_failed_message': ['reason'],
    'studio_failed_message_generic': [],
    'model_download_title_generic': [],
    'model_download_title': ['modelLabel'],
    'model_download_completed_message': [],
    'model_download_discovery_queued_message': [],
    'model_download_discovery_deferred_message': [],
    'model_download_failed_message': ['reason'],
    'model_download_failed_message_generic': [],
    'api_rate_limit_applied_message': ['scopeLabel', 'failureCount'],
    'api_rate_limit_applied_title': ['scopeLabel'],
    'tool_approval_required_title': [],
    'tool_approval_required_message': ['toolName'],
    'ask_user_required_title': [],
    'ask_user_required_message': [],
    'vault_secret_request_required_title': [],
    'vault_secret_request_required_message': [],
    'automation_completed_title': [],
    'automation_completed_message': ['automationTitle'],
    'automation_completed_message_generic': [],
    'automation_completed_message_with_excerpt': ['automationTitle', 'excerpt'],
    'automation_completed_message_with_excerpt_generic': ['excerpt'],
    'automation_failed_title': [],
    'automation_failed_message': ['automationTitle'],
    'automation_failed_message_generic': [],
    'automation_failed_message_with_status': ['automationTitle', 'statusMessage'],
    'automation_failed_message_with_status_generic': ['statusMessage'],
    'automation_stopped_title': [],
    'automation_stopped_message': ['automationTitle', 'statusMessage'],
    'automation_stopped_message_generic': ['statusMessage'],
    'backup_operation_failed_message': ['operationLabel', 'failureCount'],
    'backup_operation_failed_title': ['operationLabel'],
    'mail_new_title': ['accountLabel'],
    'openai_quota_exhausted_message': ['keyLabel', 'windowLabel'],
    'openai_quota_exhausted_title': ['keyLabel'],
    'mail_new_message': ['from', 'subject'],
    'mail_sync_failure_title': ['accountLabel'],
    'mail_sync_failure_message': ['reason'],
    'messaging_account_degraded_title': [],
    'messaging_account_degraded_message': ['accountLabel', 'providerLabel'],
    'messaging_account_recovered_title': [],
    'messaging_account_recovered_message': ['accountLabel', 'providerLabel'],
    'calendar_invite_update_title': ['accountLabel'],
    'calendar_invite_update_message': ['summary', 'start'],
    'calendar_reminder_due_title': ['accountLabel'],
    'calendar_reminder_due_message': ['summary', 'start'],
    'calendar_reminder_missed_title': ['accountLabel'],
    'calendar_reminder_missed_message': ['summary', 'start'],
    'calendar_sync_failure_title': ['accountLabel'],
    'calendar_sync_failure_message': ['reason'],
    'low_disk_space_message': ['operationLabel', 'deficit'],
    'low_disk_space_title': ['operationLabel'],
    'security_login_throttle_title': [],
    'security_login_throttle_message': ['attemptCount', 'windowMinutes'],
    'plugin_backend_update_title': [],
    'plugin_backend_update_message': ['pluginName'],
    'plugin_circuit_breaker_tripped_title': [],
    'plugin_circuit_breaker_tripped_message': ['pluginName']
};

const isNotificationTemplateId = (value: string): value is NotificationTemplateId => {
    return hasOwn(NOTIFICATION_TEMPLATE_REQUIRED_PARAMETER_KEYS, value);
};

export { STUDIO_NOTIFICATION_ID_PREFIX, NOTIFICATION_TEMPLATE_REQUIRED_PARAMETER_KEYS, isNotificationTemplateId };

const NOTIFICATION_NEGOTIATED_TEMPLATES =
    'people_title,people_message,model_discovery_title,model_discovery_completed_message,model_discovery_partial_message,model_discovery_failed_message,studio_title,studio_completed_message,studio_failed_message,studio_failed_message_generic,model_pool_title,model_pool_impaired_message,model_pool_recovered_message,storage_headroom_title,storage_headroom_message,gpu_temperature_title,gpu_temperature_message,plugin_backend_update_title,plugin_backend_update_message,automation_completed_message_with_excerpt,automation_completed_message_with_excerpt_generic,model_download_title,model_download_title_generic,model_download_completed_message,model_download_discovery_queued_message,model_download_discovery_deferred_message,model_download_failed_message,model_download_failed_message_generic,openai_quota_approaching_title,openai_quota_approaching_message,knowledge_processing_title,knowledge_processing_title_generic,knowledge_indexed_message,knowledge_partially_indexed_message,knowledge_not_indexed_message,storage_space_low_title,storage_space_low_message,gpu_startup_settings_disabled_title,gpu_startup_settings_disabled_message,mcp_server_unreachable_title,mcp_server_unreachable_message,backup_overdue_title,backup_overdue_message,tls_certificate_expiring_title,tls_certificate_expiring_message,soai_update_available_title,soai_update_available_message,account_credentials_changed_title,account_credentials_changed_message,account_role_changed_title,account_administrator_granted_message,account_administrator_removed_message';
const NOTIFICATION_HEADERS = { 'X-SoAI-Notification-Templates': NOTIFICATION_NEGOTIATED_TEMPLATES };
export { NOTIFICATION_NEGOTIATED_TEMPLATES, NOTIFICATION_HEADERS };

const STUDIO_NOTIFICATION_ID_PREFIX = 'notif_studio_';
const MODEL_DOWNLOAD_NOTIFICATION_ID_PREFIX = 'notif_model_download_';
export { MODEL_DOWNLOAD_NOTIFICATION_ID_PREFIX };
