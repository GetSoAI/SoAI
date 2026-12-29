/* SoAI - Shared notifications text resolution [frontend/assets/ts/core/notifications/textResolution.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { resolveAutomationRunStatusMessage } from '@core/automation/runStatusMessage.ts';
import { isQuotaWindowName, resolveQuotaWindowLabel } from '@core/settings/quotaWindows.ts';
import { formatLocalizedDate } from '@core/localization/dateTimeFormatting.ts';
import { formatByteSize, formatTemperature } from '@core/localization/unitFormatting.ts';
import { assertNever } from '@core/assertions.ts';
import { i18n } from '@core/i18n/index.ts';
import type { NotificationText } from '@core/notifications/types.ts';

const formatNotificationTime = (epochMs: string): string => formatLocalizedDate(new Date(Number(epochMs)), { year: 'numeric', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });

const resolveNotificationText = (value: NotificationText): string => {
    if (value.textType === 'text') {
        return value.text;
    }
    switch (value.template) {
        case 'model_discovery_title':
            return i18n.t('notifications.modelDiscovery.title');
        case 'model_discovery_completed_message':
            return i18n.t('notifications.modelDiscovery.completed', { newModelCount: i18n.formatNumber(Number(value.parameters.newModelCount)) });
        case 'model_discovery_partial_message':
            return i18n.t('notifications.modelDiscovery.partial', { newModelCount: i18n.formatNumber(Number(value.parameters.newModelCount)), scopeCount: i18n.formatNumber(Number(value.parameters.scopeCount)) });
        case 'model_discovery_failed_message':
            return i18n.t('notifications.modelDiscovery.failed', { newModelCount: i18n.formatNumber(Number(value.parameters.newModelCount)), reason: value.parameters.reason });
        case 'people_title':
            return i18n.t('chat.people.title');
        case 'people_message':
            return i18n.t('chat.people.notification');
        case 'studio_title':
            return i18n.t('notifications.studio.title');
        case 'studio_completed_message':
            return i18n.t('notifications.studio.completed');
        case 'studio_failed_message':
            return i18n.t('notifications.studio.failed', { reason: value.parameters.reason });
        case 'studio_failed_message_generic':
            return i18n.t('notifications.studio.failedGeneric');
        case 'storage_headroom_title':
            return i18n.t('notifications.storage.headroom.title', { storageLabel: value.parameters.storageLabel });
        case 'storage_headroom_message':
            return i18n.t('notifications.storage.headroom.message', { available: formatByteSize(Number(value.parameters.availableBytes)), tolerance: formatByteSize(Number(value.parameters.toleranceBytes)) });
        case 'storage_space_low_title':
            return i18n.t('notifications.storage.spaceLow.title', { storageLabel: value.parameters.storageLabel });
        case 'storage_space_low_message':
            return i18n.t('notifications.storage.spaceLow.message', { available: formatByteSize(Number(value.parameters.availableBytes)), total: formatByteSize(Number(value.parameters.totalBytes)) });
        case 'gpu_startup_settings_disabled_title':
            return i18n.t('notifications.gpuStartup.title');
        case 'gpu_startup_settings_disabled_message':
            return i18n.t('notifications.gpuStartup.message');
        case 'mcp_server_unreachable_title':
            return i18n.t('notifications.mcpUnreachable.title');
        case 'mcp_server_unreachable_message':
            return i18n.t('notifications.mcpUnreachable.message', { serverLabels: value.parameters.serverLabels });
        case 'backup_overdue_title':
            return i18n.t('notifications.backup.overdue.title');
        case 'backup_overdue_message':
            return i18n.t('notifications.backup.overdue.message', { lastSuccess: formatNotificationTime(value.parameters.lastSuccessAtMs) });
        case 'tls_certificate_expiring_title':
            return i18n.t('notifications.tlsCertificate.title');
        case 'tls_certificate_expiring_message':
            return i18n.t('notifications.tlsCertificate.message', { expiry: formatNotificationTime(value.parameters.expiresAtMs) });
        case 'soai_update_available_title':
            return i18n.t('notifications.soaiUpdate.title');
        case 'soai_update_available_message':
            return i18n.t('notifications.soaiUpdate.message', { version: value.parameters.version });
        case 'account_credentials_changed_title':
            return i18n.t('notifications.account.passwordChanged.title');
        case 'account_credentials_changed_message':
            return i18n.t('notifications.account.passwordChanged.message');
        case 'account_role_changed_title':
            return i18n.t('notifications.account.roleChanged.title');
        case 'account_administrator_granted_message':
            return i18n.t('notifications.account.roleChanged.granted');
        case 'account_administrator_removed_message':
            return i18n.t('notifications.account.roleChanged.removed');
        case 'model_pool_title':
            return i18n.t('notifications.modelPool.title', { poolLabel: value.parameters.poolLabel });
        case 'model_pool_impaired_message':
            return i18n.t('notifications.modelPool.impaired');
        case 'model_pool_recovered_message':
            return i18n.t('notifications.modelPool.recovered');
        case 'gpu_temperature_title':
            return i18n.t('notifications.gpuThermal.title', { deviceLabel: value.parameters.deviceLabel });
        case 'gpu_temperature_message':
            return i18n.t('notifications.gpuThermal.message', { temperature: formatTemperature(Number(value.parameters.temperatureCelsius)) });
        case 'knowledge_processing_title_generic':
            return i18n.t('notifications.knowledge.genericTitle');
        case 'knowledge_processing_title':
            return i18n.t('notifications.knowledge.title', { attachmentLabel: value.parameters.attachmentLabel });
        case 'knowledge_indexed_message': {
            const count = Number(value.parameters.indexedCount);
            return i18n.plural('notifications.knowledge.indexed', count, { indexedCount: i18n.formatNumber(count) });
        }
        case 'knowledge_partially_indexed_message':
            return i18n.t('notifications.knowledge.partial', { indexedCount: i18n.formatNumber(Number(value.parameters.indexedCount)), nonIndexedCount: i18n.formatNumber(Number(value.parameters.nonIndexedCount)) });
        case 'knowledge_not_indexed_message': {
            const count = Number(value.parameters.nonIndexedCount);
            return i18n.plural('notifications.knowledge.notIndexed', count, { nonIndexedCount: i18n.formatNumber(count) });
        }
        case 'model_download_title_generic':
            return i18n.t('notifications.download.genericTitle');
        case 'model_download_title':
            return i18n.t('notifications.download.title', { modelLabel: value.parameters.modelLabel });
        case 'model_download_completed_message':
            return i18n.t('notifications.download.completed');
        case 'model_download_discovery_queued_message':
            return i18n.t('notifications.download.queued');
        case 'model_download_discovery_deferred_message':
            return i18n.t('notifications.download.deferred');
        case 'model_download_failed_message':
            return i18n.t('notifications.download.failed', { reason: value.parameters.reason });
        case 'model_download_failed_message_generic':
            return i18n.t('notifications.download.failedGeneric');
        case 'openai_quota_approaching_title':
            return i18n.t('notifications.openaiQuota.approaching.title', { keyLabel: value.parameters.keyLabel });
        case 'openai_quota_approaching_message': {
            const windowName = value.parameters.windowName;
            if (!isQuotaWindowName(windowName)) throw new TypeError('Quota notification window is invalid');
            return i18n.t('notifications.openaiQuota.approaching.message', { windowLabel: resolveQuotaWindowLabel(windowName), resetTime: formatNotificationTime(value.parameters.resetAtMs) });
        }
        case 'openai_quota_exhausted_message':
            return i18n.t('notifications.openaiQuota.exhausted.message', { keyLabel: value.parameters.keyLabel, windowLabel: value.parameters.windowLabel });
        case 'openai_quota_exhausted_title':
            return i18n.t('notifications.openaiQuota.exhausted.title', { keyLabel: value.parameters.keyLabel });
        case 'api_rate_limit_applied_message':
            return i18n.t('notifications.apiRateLimit.applied.message', { scopeLabel: value.parameters.scopeLabel, failureCount: value.parameters.failureCount });
        case 'api_rate_limit_applied_title':
            return i18n.t('notifications.apiRateLimit.applied.title', { scopeLabel: value.parameters.scopeLabel });
        case 'tool_approval_required_title':
            return i18n.t('notifications.toolApproval.required.title');
        case 'tool_approval_required_message':
            return i18n.t('notifications.toolApproval.required.message', { toolName: value.parameters.toolName });
        case 'ask_user_required_title':
            return i18n.t('notifications.askUser.required.title');
        case 'ask_user_required_message':
            return i18n.t('notifications.askUser.required.message');
        case 'vault_secret_request_required_title':
            return i18n.t('notifications.vaultSecretRequest.required.title');
        case 'vault_secret_request_required_message':
            return i18n.t('notifications.vaultSecretRequest.required.message');
        case 'automation_completed_title':
            return i18n.t('notifications.automation.completed.title');
        case 'automation_completed_message':
            return i18n.t('notifications.automation.completed.message', { automationTitle: value.parameters.automationTitle });
        case 'automation_completed_message_generic':
            return i18n.t('notifications.automation.completed.messageGeneric');
        case 'automation_completed_message_with_excerpt':
            return i18n.t('notifications.automation.completed.messageWithExcerpt', { automationTitle: value.parameters.automationTitle, excerpt: value.parameters.excerpt });
        case 'automation_completed_message_with_excerpt_generic':
            return i18n.t('notifications.automation.completed.messageWithExcerptGeneric', { excerpt: value.parameters.excerpt });
        case 'automation_failed_title':
            return i18n.t('notifications.automation.failed.title');
        case 'automation_failed_message':
            return i18n.t('notifications.automation.failed.message', { automationTitle: value.parameters.automationTitle });
        case 'automation_failed_message_generic':
            return i18n.t('notifications.automation.failed.messageGeneric');
        case 'automation_failed_message_with_status':
            return i18n.t('notifications.automation.failed.messageWithStatus', { automationTitle: value.parameters.automationTitle, statusMessage: resolveAutomationRunStatusMessage(value.parameters.statusMessage) });
        case 'automation_failed_message_with_status_generic':
            return i18n.t('notifications.automation.failed.messageWithStatusGeneric', { statusMessage: resolveAutomationRunStatusMessage(value.parameters.statusMessage) });
        case 'automation_stopped_title':
            return i18n.t('notifications.automation.stopped.title');
        case 'automation_stopped_message':
            return i18n.t('notifications.automation.stopped.message', { automationTitle: value.parameters.automationTitle, statusMessage: resolveAutomationRunStatusMessage(value.parameters.statusMessage) });
        case 'automation_stopped_message_generic':
            return i18n.t('notifications.automation.stopped.messageGeneric', { statusMessage: resolveAutomationRunStatusMessage(value.parameters.statusMessage) });
        case 'backup_operation_failed_message':
            return i18n.t('notifications.backup.operationFailed.message', { operationLabel: value.parameters.operationLabel, failureCount: value.parameters.failureCount });
        case 'backup_operation_failed_title':
            return i18n.t('notifications.backup.operationFailed.title', { operationLabel: value.parameters.operationLabel });
        case 'mail_new_title':
            return i18n.t('notifications.mail.new.title', { accountLabel: value.parameters.accountLabel });
        case 'mail_new_message':
            return i18n.t('notifications.mail.new.message', { from: value.parameters.from, subject: value.parameters.subject });
        case 'mail_sync_failure_title':
            return i18n.t('notifications.mail.syncFailure.title', { accountLabel: value.parameters.accountLabel });
        case 'mail_sync_failure_message':
            return i18n.t('notifications.mail.syncFailure.message', { reason: value.parameters.reason });
        case 'messaging_account_degraded_title':
            return i18n.t('notifications.messaging.degraded.title');
        case 'messaging_account_degraded_message':
            return i18n.t('notifications.messaging.degraded.message', { accountLabel: value.parameters.accountLabel, providerLabel: value.parameters.providerLabel });
        case 'messaging_account_recovered_title':
            return i18n.t('notifications.messaging.recovered.title');
        case 'messaging_account_recovered_message':
            return i18n.t('notifications.messaging.recovered.message', { accountLabel: value.parameters.accountLabel, providerLabel: value.parameters.providerLabel });
        case 'calendar_invite_update_title':
            return i18n.t('notifications.calendar.inviteUpdate.title', { accountLabel: value.parameters.accountLabel });
        case 'calendar_invite_update_message':
            return i18n.t('notifications.calendar.inviteUpdate.message', { summary: value.parameters.summary, start: value.parameters.start });
        case 'calendar_reminder_due_title':
            return i18n.t('notifications.calendar.reminderDue.title', { accountLabel: value.parameters.accountLabel });
        case 'calendar_reminder_due_message':
            return i18n.t('notifications.calendar.reminderDue.message', { summary: value.parameters.summary, start: value.parameters.start });
        case 'calendar_reminder_missed_title':
            return i18n.t('notifications.calendar.reminderMissed.title', { accountLabel: value.parameters.accountLabel });
        case 'calendar_reminder_missed_message':
            return i18n.t('notifications.calendar.reminderMissed.message', { summary: value.parameters.summary, start: value.parameters.start });
        case 'calendar_sync_failure_title':
            return i18n.t('notifications.calendar.syncFailure.title', { accountLabel: value.parameters.accountLabel });
        case 'calendar_sync_failure_message':
            return i18n.t('notifications.calendar.syncFailure.message', { reason: value.parameters.reason });
        case 'low_disk_space_message':
            return i18n.t('notifications.storage.lowDisk.message', { operationLabel: value.parameters.operationLabel, deficit: value.parameters.deficit });
        case 'low_disk_space_title':
            return i18n.t('notifications.storage.lowDisk.title', { operationLabel: value.parameters.operationLabel });
        case 'security_login_throttle_title':
            return i18n.t('notifications.security.loginThrottle.title');
        case 'security_login_throttle_message':
            return i18n.t('notifications.security.loginThrottle.message', { attemptCount: value.parameters.attemptCount, windowMinutes: value.parameters.windowMinutes });
        case 'plugin_backend_update_title':
            return i18n.t('plugins.notifications.backendUpdateTitle');
        case 'plugin_backend_update_message':
            return i18n.t('plugins.notifications.backendUpdateMessage', { pluginName: value.parameters.pluginName });
        case 'plugin_circuit_breaker_tripped_title':
            return i18n.t('plugins.notifications.circuitBreakerTrippedTitle');
        case 'plugin_circuit_breaker_tripped_message':
            return i18n.t('plugins.notifications.circuitBreakerTrippedMessage', { pluginName: value.parameters.pluginName });
        default:
            return assertNever(value, 'Notification template is invalid');
    }
};

export { resolveNotificationText };
