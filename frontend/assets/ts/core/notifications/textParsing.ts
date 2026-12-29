/* SoAI - Shared notifications text parsing [frontend/assets/ts/core/notifications/textParsing.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isQuotaWindowName } from '@core/settings/quotaWindows.ts';
import { isEpochMsNumber } from '@core/time/epochMs.ts';
import { NOTIFICATION_TEMPLATE_REQUIRED_PARAMETER_KEYS, isNotificationTemplateId } from '@core/notifications/contracts.ts';
import type { NotificationTemplateId, NotificationText } from '@core/notifications/types.ts';
import { assertAllowedNotificationKeys, hasNoParameters, parseOrderedStringParameters, parseSingleStringParameter } from '@core/notifications/valueParsing.ts';
import type { JsonValue } from '@core/types/jsonValues.ts';
import { isNonNegativeInteger, isPositiveInteger, isPlainObject, isString } from '@core/typeGuards.ts';

const NOTIFICATION_TEXT_PLAIN_KEYS: ReadonlySet<string> = Object.freeze(new Set(['text_type', 'text']));
const NOTIFICATION_TEXT_TEMPLATE_KEYS: ReadonlySet<string> = Object.freeze(new Set(['text_type', 'template', 'params']));
type TemplateNotificationText = Extract<NotificationText, { textType: 'template' }>;

const parseTemplateNotificationText = (template: NotificationTemplateId, parametersValue: JsonValue | null | undefined): TemplateNotificationText | null => {
    switch (template) {
        case 'model_discovery_title':
        case 'people_title':
        case 'people_message':
        case 'studio_title':
        case 'studio_completed_message':
        case 'studio_failed_message_generic':
        case 'model_download_title_generic':
        case 'knowledge_processing_title_generic':
        case 'model_pool_impaired_message':
        case 'model_pool_recovered_message':
        case 'model_download_completed_message':
        case 'model_download_discovery_queued_message':
        case 'model_download_discovery_deferred_message':
        case 'model_download_failed_message_generic':
        case 'tool_approval_required_title':
        case 'ask_user_required_title':
        case 'ask_user_required_message':
        case 'vault_secret_request_required_title':
        case 'vault_secret_request_required_message':
        case 'automation_completed_title':
        case 'automation_completed_message_generic':
        case 'automation_failed_title':
        case 'automation_failed_message_generic':
        case 'automation_stopped_title':
        case 'messaging_account_degraded_title':
        case 'messaging_account_recovered_title':
        case 'security_login_throttle_title':
        case 'plugin_backend_update_title':
        case 'gpu_startup_settings_disabled_title':
        case 'gpu_startup_settings_disabled_message':
        case 'mcp_server_unreachable_title':
        case 'backup_overdue_title':
        case 'tls_certificate_expiring_title':
        case 'soai_update_available_title':
        case 'account_credentials_changed_title':
        case 'account_credentials_changed_message':
        case 'account_role_changed_title':
        case 'account_administrator_granted_message':
        case 'account_administrator_removed_message':
        case 'plugin_circuit_breaker_tripped_title': {
            return hasNoParameters(parametersValue) ? { textType: 'template', template } : null;
        }
        case 'model_discovery_completed_message': {
            const parameters = parseSingleStringParameter(parametersValue, 'newModelCount');
            const newModelCount = parameters?.['newModelCount'];
            return newModelCount === undefined || !isNonNegativeInteger(Number(newModelCount)) ? null : { textType: 'template', template, parameters: { newModelCount } };
        }
        case 'model_discovery_partial_message': {
            const parameters = parseOrderedStringParameters(parametersValue, ['newModelCount', 'scopeCount']);
            const newModelCount = parameters?.['newModelCount'];
            const scopeCount = parameters?.['scopeCount'];
            return newModelCount === undefined || !isNonNegativeInteger(Number(newModelCount)) || scopeCount === undefined || !isPositiveInteger(Number(scopeCount)) ? null : { textType: 'template', template, parameters: { newModelCount, scopeCount } };
        }
        case 'model_discovery_failed_message': {
            const parameters = parseOrderedStringParameters(parametersValue, ['newModelCount', 'reason']);
            const newModelCount = parameters?.['newModelCount'];
            const reason = parameters?.['reason'];
            return newModelCount === undefined || !isNonNegativeInteger(Number(newModelCount)) || reason === undefined ? null : { textType: 'template', template, parameters: { newModelCount, reason } };
        }
        case 'knowledge_processing_title': {
            const parameters = parseSingleStringParameter(parametersValue, 'attachmentLabel');
            const attachmentLabel = parameters?.['attachmentLabel'];
            return attachmentLabel === undefined ? null : { textType: 'template', template, parameters: { attachmentLabel } };
        }
        case 'knowledge_indexed_message': {
            const parameters = parseSingleStringParameter(parametersValue, 'indexedCount');
            const indexedCount = parameters?.['indexedCount'];
            return indexedCount === undefined || !isPositiveInteger(Number(indexedCount)) ? null : { textType: 'template', template, parameters: { indexedCount } };
        }
        case 'knowledge_not_indexed_message': {
            const parameters = parseSingleStringParameter(parametersValue, 'nonIndexedCount');
            const nonIndexedCount = parameters?.['nonIndexedCount'];
            return nonIndexedCount === undefined || !isNonNegativeInteger(Number(nonIndexedCount)) ? null : { textType: 'template', template, parameters: { nonIndexedCount } };
        }
        case 'knowledge_partially_indexed_message': {
            const parameters = parseOrderedStringParameters(parametersValue, ['indexedCount', 'nonIndexedCount']);
            const indexedCount = parameters?.['indexedCount'];
            const nonIndexedCount = parameters?.['nonIndexedCount'];
            return indexedCount === undefined || !isPositiveInteger(Number(indexedCount)) || nonIndexedCount === undefined || !isNonNegativeInteger(Number(nonIndexedCount)) ? null : { textType: 'template', template, parameters: { indexedCount, nonIndexedCount } };
        }
        case 'storage_space_low_title':
        case 'storage_headroom_title': {
            const parameters = parseSingleStringParameter(parametersValue, 'storageLabel');
            const storageLabel = parameters?.['storageLabel'];
            return storageLabel === undefined ? null : { textType: 'template', template, parameters: { storageLabel } };
        }
        case 'storage_headroom_message': {
            const parameters = parseOrderedStringParameters(parametersValue, ['availableBytes', 'toleranceBytes']);
            const availableBytes = parameters?.['availableBytes'];
            const toleranceBytes = parameters?.['toleranceBytes'];
            return availableBytes === undefined || toleranceBytes === undefined || !isNonNegativeInteger(Number(availableBytes)) || !isPositiveInteger(Number(toleranceBytes)) || Number(availableBytes) >= Number(toleranceBytes) ? null : { textType: 'template', template, parameters: { availableBytes, toleranceBytes } };
        }
        case 'storage_space_low_message': {
            const parameters = parseOrderedStringParameters(parametersValue, ['availableBytes', 'totalBytes']);
            const availableBytes = parameters?.['availableBytes'];
            const totalBytes = parameters?.['totalBytes'];
            return availableBytes === undefined || totalBytes === undefined || !isNonNegativeInteger(Number(availableBytes)) || !isPositiveInteger(Number(totalBytes)) || Number(availableBytes) >= Number(totalBytes) ? null : { textType: 'template', template, parameters: { availableBytes, totalBytes } };
        }
        case 'mcp_server_unreachable_message': {
            const parameters = parseSingleStringParameter(parametersValue, 'serverLabels');
            const serverLabels = parameters?.['serverLabels'];
            return serverLabels === undefined ? null : { textType: 'template', template, parameters: { serverLabels } };
        }
        case 'backup_overdue_message': {
            const parameters = parseSingleStringParameter(parametersValue, 'lastSuccessAtMs');
            const lastSuccessAtMs = parameters?.['lastSuccessAtMs'];
            return lastSuccessAtMs === undefined || !isEpochMsNumber(Number(lastSuccessAtMs)) ? null : { textType: 'template', template, parameters: { lastSuccessAtMs } };
        }
        case 'tls_certificate_expiring_message': {
            const parameters = parseSingleStringParameter(parametersValue, 'expiresAtMs');
            const expiresAtMs = parameters?.['expiresAtMs'];
            return expiresAtMs === undefined || !isEpochMsNumber(Number(expiresAtMs)) ? null : { textType: 'template', template, parameters: { expiresAtMs } };
        }
        case 'soai_update_available_message': {
            const parameters = parseSingleStringParameter(parametersValue, 'version');
            const version = parameters?.['version'];
            return version === undefined ? null : { textType: 'template', template, parameters: { version } };
        }
        case 'gpu_temperature_title': {
            const parameters = parseSingleStringParameter(parametersValue, 'deviceLabel');
            const deviceLabel = parameters?.['deviceLabel'];
            return deviceLabel === undefined ? null : { textType: 'template', template, parameters: { deviceLabel } };
        }
        case 'gpu_temperature_message': {
            const parameters = parseSingleStringParameter(parametersValue, 'temperatureCelsius');
            const temperatureCelsius = parameters?.['temperatureCelsius'];
            const temperature = Number(temperatureCelsius);
            return temperatureCelsius === undefined || !Number.isFinite(temperature) || temperature < 100 ? null : { textType: 'template', template, parameters: { temperatureCelsius } };
        }
        case 'model_pool_title': {
            const parameters = parseSingleStringParameter(parametersValue, 'poolLabel');
            const poolLabel = parameters?.['poolLabel'];
            return poolLabel === undefined ? null : { textType: 'template', template, parameters: { poolLabel } };
        }
        case 'model_download_title': {
            const parameters = parseSingleStringParameter(parametersValue, 'modelLabel');
            const modelLabel = parameters?.['modelLabel'];
            return modelLabel === undefined ? null : { textType: 'template', template, parameters: { modelLabel } };
        }
        case 'tool_approval_required_message': {
            const parameters = parseSingleStringParameter(parametersValue, 'toolName');
            const toolName = parameters?.['toolName'];
            return toolName === undefined ? null : { textType: 'template', template, parameters: { toolName } };
        }
        case 'automation_completed_message':
        case 'automation_failed_message': {
            const parameters = parseSingleStringParameter(parametersValue, 'automationTitle');
            const automationTitle = parameters?.['automationTitle'];
            return automationTitle === undefined ? null : { textType: 'template', template, parameters: { automationTitle } };
        }
        case 'openai_quota_approaching_title':
        case 'openai_quota_exhausted_title': {
            const parameters = parseSingleStringParameter(parametersValue, 'keyLabel');
            const keyLabel = parameters?.['keyLabel'];
            return keyLabel === undefined ? null : { textType: 'template', template, parameters: { keyLabel } };
        }
        case 'api_rate_limit_applied_title': {
            const parameters = parseSingleStringParameter(parametersValue, 'scopeLabel');
            const scopeLabel = parameters?.['scopeLabel'];
            return scopeLabel === undefined ? null : { textType: 'template', template, parameters: { scopeLabel } };
        }
        case 'backup_operation_failed_title':
        case 'low_disk_space_title': {
            const parameters = parseSingleStringParameter(parametersValue, 'operationLabel');
            const operationLabel = parameters?.['operationLabel'];
            return operationLabel === undefined ? null : { textType: 'template', template, parameters: { operationLabel } };
        }
        case 'automation_completed_message_with_excerpt': {
            const parameters = parseOrderedStringParameters(parametersValue, ['automationTitle', 'excerpt']);
            const automationTitle = parameters?.['automationTitle'];
            const excerpt = parameters?.['excerpt'];
            return automationTitle === undefined || excerpt === undefined ? null : { textType: 'template', template, parameters: { automationTitle, excerpt } };
        }
        case 'automation_completed_message_with_excerpt_generic': {
            const parameters = parseSingleStringParameter(parametersValue, 'excerpt');
            const excerpt = parameters?.['excerpt'];
            return excerpt === undefined ? null : { textType: 'template', template, parameters: { excerpt } };
        }
        case 'automation_stopped_message':
        case 'automation_failed_message_with_status': {
            const parameters = parseOrderedStringParameters(parametersValue, ['automationTitle', 'statusMessage']);
            const automationTitle = parameters?.['automationTitle'];
            const statusMessage = parameters?.['statusMessage'];
            return automationTitle === undefined || statusMessage === undefined ? null : { textType: 'template', template, parameters: { automationTitle, statusMessage } };
        }
        case 'openai_quota_approaching_message': {
            const parameters = parseOrderedStringParameters(parametersValue, ['windowName', 'resetAtMs']);
            const windowName = parameters?.['windowName'];
            const resetAtMs = parameters?.['resetAtMs'];
            return windowName === undefined || !isQuotaWindowName(windowName) || resetAtMs === undefined || !isEpochMsNumber(Number(resetAtMs)) ? null : { textType: 'template', template, parameters: { windowName, resetAtMs } };
        }
        case 'openai_quota_exhausted_message': {
            const parameters = parseOrderedStringParameters(parametersValue, ['keyLabel', 'windowLabel']);
            const keyLabel = parameters?.['keyLabel'];
            const windowLabel = parameters?.['windowLabel'];
            return keyLabel === undefined || windowLabel === undefined ? null : { textType: 'template', template, parameters: { keyLabel, windowLabel } };
        }
        case 'api_rate_limit_applied_message': {
            const parameters = parseOrderedStringParameters(parametersValue, ['scopeLabel', 'failureCount']);
            const scopeLabel = parameters?.['scopeLabel'];
            const failureCount = parameters?.['failureCount'];
            return scopeLabel === undefined || failureCount === undefined ? null : { textType: 'template', template, parameters: { scopeLabel, failureCount } };
        }
        case 'backup_operation_failed_message': {
            const parameters = parseOrderedStringParameters(parametersValue, ['operationLabel', 'failureCount']);
            const operationLabel = parameters?.['operationLabel'];
            const failureCount = parameters?.['failureCount'];
            return operationLabel === undefined || failureCount === undefined ? null : { textType: 'template', template, parameters: { operationLabel, failureCount } };
        }
        case 'security_login_throttle_message': {
            const parameters = parseOrderedStringParameters(parametersValue, ['attemptCount', 'windowMinutes']);
            const attemptCount = parameters?.['attemptCount'];
            const windowMinutes = parameters?.['windowMinutes'];
            return attemptCount === undefined || windowMinutes === undefined ? null : { textType: 'template', template, parameters: { attemptCount, windowMinutes } };
        }
        case 'low_disk_space_message': {
            const parameters = parseOrderedStringParameters(parametersValue, ['operationLabel', 'deficit']);
            const operationLabel = parameters?.['operationLabel'];
            const deficit = parameters?.['deficit'];
            return operationLabel === undefined || deficit === undefined ? null : { textType: 'template', template, parameters: { operationLabel, deficit } };
        }
        case 'automation_stopped_message_generic':
        case 'automation_failed_message_with_status_generic': {
            const parameters = parseSingleStringParameter(parametersValue, 'statusMessage');
            const statusMessage = parameters?.['statusMessage'];
            return statusMessage === undefined ? null : { textType: 'template', template, parameters: { statusMessage } };
        }
        case 'mail_new_title':
        case 'mail_sync_failure_title':
        case 'calendar_invite_update_title':
        case 'calendar_reminder_due_title':
        case 'calendar_reminder_missed_title':
        case 'calendar_sync_failure_title': {
            const parameters = parseSingleStringParameter(parametersValue, 'accountLabel');
            const accountLabel = parameters?.['accountLabel'];
            return accountLabel === undefined ? null : { textType: 'template', template, parameters: { accountLabel } };
        }
        case 'mail_new_message': {
            const parameters = parseOrderedStringParameters(parametersValue, ['from', 'subject']);
            const from = parameters?.['from'];
            const subject = parameters?.['subject'];
            return from === undefined || subject === undefined ? null : { textType: 'template', template, parameters: { from, subject } };
        }
        case 'messaging_account_degraded_message':
        case 'messaging_account_recovered_message': {
            const parameters = parseOrderedStringParameters(parametersValue, ['accountLabel', 'providerLabel']);
            const accountLabel = parameters?.['accountLabel'];
            const providerLabel = parameters?.['providerLabel'];
            return accountLabel === undefined || providerLabel === undefined ? null : { textType: 'template', template, parameters: { accountLabel, providerLabel } };
        }
        case 'studio_failed_message':
        case 'model_download_failed_message':
        case 'mail_sync_failure_message':
        case 'calendar_sync_failure_message': {
            const parameters = parseSingleStringParameter(parametersValue, 'reason');
            const reason = parameters?.['reason'];
            return reason === undefined ? null : { textType: 'template', template, parameters: { reason } };
        }
        case 'plugin_backend_update_message':
        case 'plugin_circuit_breaker_tripped_message': {
            const parameters = parseSingleStringParameter(parametersValue, 'pluginName');
            const pluginName = parameters?.['pluginName'];
            return pluginName === undefined ? null : { textType: 'template', template, parameters: { pluginName } };
        }
        case 'calendar_invite_update_message':
        case 'calendar_reminder_due_message':
        case 'calendar_reminder_missed_message': {
            const parameters = parseOrderedStringParameters(parametersValue, ['summary', 'start']);
            const summary = parameters?.['summary'];
            const start = parameters?.['start'];
            return summary === undefined || start === undefined ? null : { textType: 'template', template, parameters: { summary, start } };
        }
        default:
            return null;
    }
};

const parseNotificationText = (value: JsonValue | null | undefined, options: { strict: boolean; label: string }): NotificationText => {
    if (!isPlainObject(value)) {
        throw new TypeError(`${options.label} must be an object`);
    }
    const textTypeValue = value['text_type'];
    if (textTypeValue === 'text') {
        if (options.strict) {
            assertAllowedNotificationKeys(value, NOTIFICATION_TEXT_PLAIN_KEYS, options.label);
        }
        const textValue = value['text'];
        if (!isString(textValue) || !textValue.trim()) {
            throw new TypeError(`${options.label}.text must be a non-empty string`);
        }
        return { textType: 'text', text: textValue.trim() };
    }
    if (textTypeValue === 'template') {
        if (options.strict) {
            assertAllowedNotificationKeys(value, NOTIFICATION_TEXT_TEMPLATE_KEYS, options.label);
        }
        const templateValue = value['template'];
        if (!isString(templateValue) || !templateValue.trim()) {
            throw new TypeError(`${options.label}.template must be a non-empty string`);
        }
        const template = templateValue.trim();
        if (!isNotificationTemplateId(template)) {
            throw new TypeError(`${options.label}.template is invalid`);
        }
        const parsed = parseTemplateNotificationText(template, value['params']);
        if (parsed === null) {
            throw new TypeError(`${options.label}.params must contain the required parameters only`);
        }
        if (options.strict) {
            const requiredKeys = NOTIFICATION_TEMPLATE_REQUIRED_PARAMETER_KEYS[template];
            const parsedParameterCount = 'parameters' in parsed ? Object.keys(parsed.parameters).length : 0;
            if (parsedParameterCount !== requiredKeys.length) {
                throw new TypeError(`${options.label}.params must contain the required parameters only`);
            }
        }
        return parsed;
    }
    throw new TypeError(`${options.label}.text_type is invalid`);
};

export { parseNotificationText };
