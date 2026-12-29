/* SoAI - Plugin download failure presentation [frontend/assets/ts/core/plugins/packageErrorPresentation.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { APIError, readApiErrorField } from '@core/apiError.ts';
import { i18n } from '@core/i18n/index.ts';
import { readApiErrorDetail } from '@core/api/errorPayloads.ts';
import { isArray, isFiniteInteger } from '@core/typeGuards.ts';

const resolvePluginPackageErrorMessage = <T>(code: string | null, failure?: T): string | null => {
    switch (code) {
        case 'clone_port_inherited':
            return i18n.t('plugins.errors.clonePort');
        case 'field_overrides_unavailable':
            return i18n.t('plugins.errors.cloneBackendRequired');
        case 'plugin_download_network_policy_violation':
            return i18n.t('plugins.errors.downloadNetworkBlocked');
        case 'plugin_download_invalid_url':
            return i18n.t('plugins.errors.downloadInvalidUrl');
        case 'plugin_download_invalid_filename':
            return i18n.t('plugins.errors.downloadInvalidFilename');
        case 'plugin_download_insecure_url':
            return i18n.t('plugins.errors.downloadInsecure');
        case 'downloads_disabled':
        case 'plugin_download_downloads_disabled':
            return i18n.t('plugins.errors.downloadDisabled');
        case 'plugin_download_conflict':
            return i18n.t('plugins.errors.downloadConflict');
        case 'plugin_download_invalid_plugin':
            return i18n.t('plugins.compatibility.reasons.broken');
        case 'plugin_download_rejected':
            return i18n.t('plugins.errors.downloadRejected');
        case 'plugin_download_redirect_error':
        case 'plugin_download_too_many_redirects':
            return i18n.t('plugins.errors.downloadRedirectFailed');
        case 'plugin_download_dns_failed':
            return i18n.t('plugins.errors.downloadDnsFailed');
        case 'plugin_download_transfer_failed':
            return i18n.t('plugins.errors.downloadTransferFailed');
        case 'download_source_unreachable':
        case 'plugin_download_connection_failed':
            return i18n.t('plugins.errors.downloadConnectionFailed');
        case 'plugin_download_timeout':
            return i18n.t('plugins.errors.downloadTimeout');
        case 'plugin_download_http_failed': {
            const status = readApiErrorField(failure, 'errorCode') ?? readApiErrorField(failure, 'error_code');
            return isFiniteInteger(status) && status >= 400 && status <= 599 ? i18n.t('plugins.errors.downloadHttpFailed', { status }) : i18n.t('plugins.errors.downloadRejected');
        }
        case 'plugin_download_schedule_failed':
        case 'plugin_download_failed':
            return i18n.t('plugins.errors.downloadStatusUnknown');
        default:
            return null;
    }
};

export { resolvePluginPackageErrorMessage };

const resolvePluginDownloadAdmissionMessage = (failure: Error): string | null => {
    if (!(failure instanceof APIError)) return null;
    if (failure.status === 401 || failure.status === 403) return i18n.t('plugins.errors.downloadAccessDenied');
    if (failure.code !== 'invalid_request_error') return null;
    const errors = readApiErrorDetail(failure, 'validation_errors');
    if (!isArray(errors)) return null;
    for (const error of errors) {
        const location = readApiErrorField(error, 'loc');
        const type = readApiErrorField(error, 'type');
        if (isArray(location) && location.includes('url') && (type === 'url_parsing' || type === 'url_scheme' || type === 'missing')) return i18n.t('plugins.errors.downloadInvalidUrl');
    }
    return null;
};

export { resolvePluginDownloadAdmissionMessage };
