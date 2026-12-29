/* SoAI - Settings feature quota modal payload [frontend/assets/ts/features/settings/apikeys/quotaModalPayload.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { ApiKeyQuotaUpdateRequest } from '@core/api/contracts/apiKeyQuotaContracts.ts';
import { readFiniteInputValueOrNull } from '@core/dom/formValues.ts';
import type { ApiKeyQuotaConfig, ApiKeyQuotaMode } from '@core/settings/contracts.ts';
import { QUOTA_WINDOWS, type QuotaWindowName } from '@core/settings/quotaWindows.ts';

type QuotaLimitField = `${QuotaWindowName}-limit` | 'hourly-window';
const QUOTA_LIMIT_FIELDS: readonly QuotaLimitField[] = ['hourly-limit', 'hourly-window', 'daily-limit', 'weekly-limit', 'monthly-limit'];
type QuotaFieldError = 'number' | 'pair' | 'maximum' | 'order';

const quotaLimitValues = (config: ApiKeyQuotaConfig): Record<QuotaLimitField, number | null> => ({
    'hourly-limit': config.hourly?.limitUnits ?? null,
    'hourly-window': config.hourly?.windowHours ?? null,
    'daily-limit': config.daily?.limitUnits ?? null,
    'weekly-limit': config.weekly?.limitUnits ?? null,
    'monthly-limit': config.monthly?.limitUnits ?? null
});

const readQuotaLimit = (input: HTMLInputElement): number | null => (input.validity.badInput ? NaN : readFiniteInputValueOrNull(input));

const validateQuotaDraft = (mode: ApiKeyQuotaMode, limits: Record<QuotaLimitField, number | null>, maximum: number): ReadonlyMap<QuotaLimitField, QuotaFieldError> => {
    const issues = new Map<QuotaLimitField, QuotaFieldError>();
    if (mode === 'none') return issues;
    for (const field of QUOTA_LIMIT_FIELDS) {
        const value = limits[field];
        if (value !== null && (!Number.isSafeInteger(value) || value < 1)) issues.set(field, 'number');
    }
    const hours = limits['hourly-window'];
    if (!issues.has('hourly-window') && hours !== null && hours > maximum) issues.set('hourly-window', 'maximum');
    if (!issues.has('hourly-limit') && !issues.has('hourly-window') && (limits['hourly-limit'] === null) !== (hours === null)) {
        issues.set(hours === null ? 'hourly-window' : 'hourly-limit', 'pair');
    }
    let previous: number | null = null;
    for (const windowName of QUOTA_WINDOWS) {
        const field: QuotaLimitField = `${windowName}-limit`;
        const value = limits[field];
        if (issues.has(field) || (windowName === 'hourly' && issues.has('hourly-window'))) previous = null;
        else if (value !== null) {
            if (previous !== null && value < previous) issues.set(field, 'order');
            previous = value;
        }
    }
    return issues;
};

const buildQuotaUpdatePayload = (mode: ApiKeyQuotaMode, limits: Record<QuotaLimitField, number | null>): ApiKeyQuotaUpdateRequest => {
    const payload: ApiKeyQuotaUpdateRequest = { mode };
    if (mode === 'none') return payload;
    const hours = limits['hourly-window'];
    for (const windowName of QUOTA_WINDOWS) {
        const limitUnits = limits[`${windowName}-limit`];
        if (limitUnits === null) continue;
        if (windowName === 'hourly') {
            if (hours === null) throw new Error('Validated hourly quota requires window hours');
            payload.hourly = { limitUnits, windowHours: hours };
        } else {
            payload[windowName] = { limitUnits };
        }
    }
    return payload;
};

export { buildQuotaUpdatePayload, QUOTA_LIMIT_FIELDS, quotaLimitValues, readQuotaLimit, validateQuotaDraft };
export type { QuotaFieldError, QuotaLimitField };
