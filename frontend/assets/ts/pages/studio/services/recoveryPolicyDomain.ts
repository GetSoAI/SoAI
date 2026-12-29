/* SoAI - Studio transient failure classification and bounded retry timing [frontend/assets/ts/pages/studio/services/recoveryPolicyDomain.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { readApiRetryAfterSeconds } from '@core/api/errorPayloads.ts';
import { APIError, isNetworkError } from '@core/apiError.ts';

const TRANSIENT_STATUSES: ReadonlySet<number> = new Set([429, 502, 503, 504]);
const TRANSIENT_CODES: ReadonlySet<string> = new Set(['database_timeout']);
const RETRY_BASE_MS = 1000;
const RETRY_LIMIT_MS = 8000;
const RETRY_AFTER_LIMIT_MS = 30_000;
const STUDIO_RECOVERY_ATTEMPTS = 5;

const isTransientStudioFailure = (error: Error): boolean => isNetworkError(error) || (error instanceof APIError && (TRANSIENT_STATUSES.has(error.status) || TRANSIENT_CODES.has(error.code ?? '')));

const isStudioMutationUncertain = (error: Error): boolean => !(error instanceof APIError) || isNetworkError(error) || error.code === 'database_timeout' || error.status === 408 || error.status === 499 || error.status >= 500;

const studioRetryDelayMs = (error: Error | null, attempt: number): number => {
    const retryAfter = error === null ? null : readApiRetryAfterSeconds(error);
    if (retryAfter !== null) return Math.min(RETRY_AFTER_LIMIT_MS, retryAfter * 1000);
    return Math.min(RETRY_LIMIT_MS, RETRY_BASE_MS * 2 ** attempt);
};

export { isStudioMutationUncertain, isTransientStudioFailure, STUDIO_RECOVERY_ATTEMPTS, studioRetryDelayMs };
