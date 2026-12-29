/* SoAI - Shared API error payloads [frontend/assets/ts/core/api/errorPayloads.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { APIError, isApiErrorMetadataRecord, type APIErrorMetadataValue } from '@core/apiError.ts';
import { extractApiErrorMessage } from '@core/errors/coerce.ts';

const readApiErrorMetadataPath = <T>(value: T, path: readonly string[]): APIErrorMetadataValue => {
    if (path.length === 0) {
        return null;
    }
    if (!isApiErrorMetadataRecord(value)) {
        return null;
    }
    const firstSegment = path[0];
    if (firstSegment === undefined) {
        return null;
    }
    let current: APIErrorMetadataValue = value[firstSegment];
    for (let index = 1; index < path.length; index += 1) {
        const segment = path[index];
        if (segment === undefined || !isApiErrorMetadataRecord(current)) {
            return null;
        }
        current = current[segment];
    }
    return current;
};

const API_ERROR_RECORD_PATHS: readonly (readonly string[])[] = [['payload'], ['payload', 'error'], ['data', 'error'], [], ['error']];

const readApiErrorRecordField = <T>(value: T, path: readonly string[]): APIErrorMetadataValue => {
    for (const recordPath of API_ERROR_RECORD_PATHS) {
        const candidate = readApiErrorMetadataPath(value, [...recordPath, ...path]);
        if (candidate !== null && candidate !== undefined) return candidate;
    }
    return null;
};

const readApiErrorDetail = <T>(value: T, field: string): APIErrorMetadataValue => readApiErrorRecordField(value, ['details', field]);

const readTaskOrApiErrorDetail = <T>(value: T, field: string): APIErrorMetadataValue => readApiErrorDetail(value, field) ?? readApiErrorMetadataPath(value, ['payload', 'result', field]);

const readApiErrorParameter = <T>(value: T): string | null => {
    const parameter = readApiErrorRecordField(value, ['param']);
    return typeof parameter === 'string' && parameter.trim() !== '' ? parameter : null;
};

const readApiRetryAfterSeconds = <T>(value: T): number | null => {
    const candidates: readonly APIErrorMetadataValue[] = [value instanceof APIError ? value.retryAfterSeconds : null, readApiErrorMetadataPath(value, ['payload', 'error', 'details', 'retry_after_seconds']), readApiErrorMetadataPath(value, ['payload', 'details', 'retry_after_seconds']), readApiErrorMetadataPath(value, ['response', 'data', 'error', 'details', 'retry_after_seconds']), readApiErrorMetadataPath(value, ['data', 'error', 'details', 'retry_after_seconds']), readApiErrorMetadataPath(value, ['retry_after_seconds'])];
    for (const candidate of candidates) {
        if (typeof candidate === 'number' && Number.isFinite(candidate) && candidate > 0) {
            return candidate;
        }
        if (typeof candidate === 'string') {
            const numeric = Number(candidate.trim());
            if (Number.isFinite(numeric) && numeric > 0) {
                return numeric;
            }
        }
    }
    return null;
};

const resolveApiErrorMessage = <T>(value: T): string | null => {
    if (value instanceof APIError) {
        return (extractApiErrorMessage(value) ?? value.message) || null;
    }
    return extractApiErrorMessage(value);
};

export { readApiErrorDetail, readApiErrorMetadataPath, readApiErrorParameter, readApiRetryAfterSeconds, readTaskOrApiErrorDetail, resolveApiErrorMessage };
