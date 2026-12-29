/* SoAI - Localized external account server failures [frontend/assets/ts/core/errors/externalAccountErrorPresentation.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { readApiErrorDetail } from '@core/api/errorPayloads.ts';
import { i18n } from '@core/i18n/index.ts';
import { isFiniteInteger, isNonEmptyString } from '@core/typeGuards.ts';

const resolveExternalAccountErrorMessage = <T>(code: string | null, failure: T): string | null => {
    const service = readApiErrorDetail(failure, 'service');
    if (!isNonEmptyString(service)) return null;
    if (code === 'external_account_authentication_failed') return i18n.t('settings.externalAccounts.errors.authenticationFailed', { service });
    const host = readApiErrorDetail(failure, 'host');
    const port = readApiErrorDetail(failure, 'port');
    if (!isNonEmptyString(host) || !isFiniteInteger(port)) return null;
    const server = { service, host, port: String(port) };
    switch (code) {
        case 'external_account_server_certificate_rejected':
            return i18n.t('settings.externalAccounts.errors.serverCertificateRejected', server);
        case 'external_account_server_interrupted':
            return i18n.t('settings.externalAccounts.errors.serverInterrupted', server);
        case 'external_account_server_timeout':
            return i18n.t('settings.externalAccounts.errors.serverTimeout', server);
        case 'external_account_server_unreachable':
            return i18n.t('settings.externalAccounts.errors.serverUnreachable', server);
        default:
            return null;
    }
};

export { resolveExternalAccountErrorMessage };
