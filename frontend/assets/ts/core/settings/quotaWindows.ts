/* SoAI - Shared API quota window labels [frontend/assets/ts/core/settings/quotaWindows.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';

type QuotaWindowName = 'hourly' | 'daily' | 'weekly' | 'monthly';

const QUOTA_WINDOWS: readonly QuotaWindowName[] = Object.freeze(['hourly', 'daily', 'weekly', 'monthly']);

const resolveQuotaWindowLabel = (windowName: QuotaWindowName): string => {
    switch (windowName) {
        case 'hourly':
            return i18n.t('settings.apiKeys.quota.windows.hourly');
        case 'daily':
            return i18n.t('settings.apiKeys.quota.windows.daily');
        case 'weekly':
            return i18n.t('settings.apiKeys.quota.windows.weekly');
        case 'monthly':
            return i18n.t('settings.apiKeys.quota.windows.monthly');
        default: {
            const exhaustive: never = windowName;
            throw new Error(`Unhandled quota window: ${exhaustive}`);
        }
    }
};

const isQuotaWindowName = (value: string): value is QuotaWindowName => QUOTA_WINDOWS.some((windowName) => windowName === value);

export { QUOTA_WINDOWS, isQuotaWindowName, resolveQuotaWindowLabel };
export type { QuotaWindowName };
