/* SoAI - Localized provider setup rejection guidance [frontend/assets/ts/core/models/providerSetupErrors.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { APIError, isNetworkError, readApiErrorField } from '@core/apiError.ts';
import { readApiErrorDetail } from '@core/api/errorPayloads.ts';
import { getErrorReference } from '@core/errors/reference.ts';
import { i18n } from '@core/i18n/index.ts';
import { toTrimmedString } from '@core/normalize.ts';
import { isArray } from '@core/typeGuards.ts';

const resolveProviderFailureReasonMessage = (reason: string | null): string | null => {
    if (reason === 'inference_authentication_failed') return i18n.t('models.errors.providerAuthentication');
    if (reason === 'provider_unreachable') return i18n.t('models.errors.providerConnection');
    if (reason === 'provider_unavailable') return i18n.t('models.discovery.providerUnavailable');
    if (reason === 'network_policy_blocked') return i18n.t('models.errors.providerPolicy');
    if (reason === 'no_supported_endpoints') return i18n.t('models.errors.providerProtocol');
    return null;
};

const resolveProviderStatusErrorMessage = <T>(status: string | null, errorPayload: T): string | null => {
    const payloadCode = toTrimmedString(readApiErrorField(errorPayload, 'code'));
    if (status === 'TIMEOUT') return resolveProviderFailureReasonMessage('provider_unreachable');
    if (status === 'UNCHECKED') return null;
    if (status === 'AUTH_REQUIRED') return resolveProviderFailureReasonMessage('inference_authentication_failed');
    if (status !== 'ERROR') return null;
    return resolveProviderFailureReasonMessage(payloadCode) ?? i18n.t('models.discovery.providerUnavailable');
};

const resolveProviderValidationErrorMessage = <T>(code: string | null, error: T): string | null => {
    if (code !== 'invalid_request_error') return null;
    const validation = readApiErrorDetail(error, 'validation');
    if (readApiErrorField(validation, 'ok') !== false) return null;
    const reason = readApiErrorField(validation, 'reason');
    const reasonMessage = resolveProviderFailureReasonMessage(toTrimmedString(reason));
    if (reasonMessage !== null) return reasonMessage;
    const models = readApiErrorField(validation, 'models');
    const status = readApiErrorField(models, 'status');
    const httpStatus = readApiErrorField(models, 'http_status');
    if (httpStatus === 429) return i18n.t('chat.stream.errors.rate_limit_error');
    if (httpStatus === 403) return i18n.t('chat.stream.errors.providerPermission');
    switch (status) {
        case 'missing':
            if (readApiErrorField(models, 'reason') === 'model_list_missing') return i18n.t('models.errors.providerProtocol');
            return i18n.t('models.errors.providerBaseUrl');
        case 'auth_failed':
            return i18n.t('models.errors.providerAuthentication');
        case 'timeout':
        case 'network_error':
            return i18n.t('models.errors.providerConnection');
        case 'certificate_rejected':
            return i18n.t('models.errors.providerCertificate');
        case 'blocked':
            return i18n.t('models.errors.providerPolicy');
        case 'server_error':
            return i18n.t('chat.stream.errors.providerUnavailable');
        case 'invalid_config':
        case 'invalid_json':
        case 'invalid_shape':
        case 'invalid_request':
            return i18n.t('models.errors.providerProtocol');
        default:
            return null;
    }
};

const resolveProviderInferenceErrorMessage = (code: string | null): string | null => {
    switch (code) {
        case 'authentication_error':
            return i18n.t('models.errors.providerAuthentication');
        case 'payment_required_error':
            return i18n.t('chat.stream.errors.payment_required_error');
        case 'forbidden_error':
            return i18n.t('chat.stream.errors.providerPermission');
        case 'rate_limit_error':
            return i18n.t('chat.stream.errors.rate_limit_error');
        case 'not_found_error':
            return i18n.t('chat.stream.errors.providerModelUnavailable');
        case 'service_unavailable':
            return i18n.t('chat.stream.errors.providerUnavailable');
        case 'timeout_error':
            return i18n.t('chat.stream.errors.timeout_error');
        case 'invalid_request_error':
            return i18n.t('chat.stream.errors.invalid_request_error');
        case 'model_output_contract_error':
            return i18n.t('models.errors.providerProtocol');
        default:
            return null;
    }
};

const resolveProviderSetupErrorMessage = (error: Error): string => {
    const validationMessage = resolveProviderValidationErrorMessage(error instanceof APIError ? (error.code ?? null) : null, error);
    if (validationMessage !== null) return validationMessage;
    if (isNetworkError(error) || (error instanceof APIError && error.code === 'database_timeout')) return i18n.t('models.errors.providerUnconfirmed');
    if (error instanceof APIError) {
        if (error.status === 403 || error.status === 401) return i18n.t('models.errors.providerAccess');
        if (error.status === 404 || error.code === 'plugin_incompatible' || error.code === 'action_not_supported') return i18n.t('models.errors.providerPluginUnavailable');
        if (error.status === 409) return i18n.t('models.errors.providerConflict');
        if (error.status === 429) return i18n.t('chat.stream.errors.rate_limit_error');
        if (error.code === 'invalid_request_error') {
            const errors = readApiErrorDetail(error, 'validation_errors');
            if (
                isArray(errors) &&
                errors.some((entry) => {
                    const location = readApiErrorField(entry, 'loc');
                    return isArray(location) && location.includes('api_url');
                })
            )
                return i18n.t('models.errors.providerBaseUrl');
        }
    }
    return `${i18n.t('models.errors.providerUnconfirmed')} ${i18n.t('app.errors.reference', { reference: getErrorReference(error) })}`;
};

export { resolveProviderInferenceErrorMessage, resolveProviderSetupErrorMessage, resolveProviderStatusErrorMessage, resolveProviderValidationErrorMessage };
