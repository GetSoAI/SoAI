/* SoAI - API and task failure normalization [frontend/assets/ts/core/errors/operationFailure.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { APIError, type APIErrorMetadataValue } from '@core/apiError.ts';
import { isTerminalTaskStatus } from '@core/tasks/operationPayloads.ts';
import { toTrimmedLower, toTrimmedString } from '@core/normalize.ts';

interface NormalizedOperationError {
    taskId: string | null;
    terminalTaskId: string | null;
    code: string | null;
    status: number | null;
    message: string;
    errorCode: number | null;
    errorMessage: string | null;
    isOfflinePolicy: boolean;
    isInsufficientDiskSpace: boolean;
}

interface TaskFailureMetadata {
    taskId?: string | null;
    status?: string | null;
    code?: string | null;
    errorCode?: number | null;
    errorMessage?: string | null;
    errorType?: string | null;
    payload?: OperationErrorValue;
}

interface OperationErrorRecord {
    readonly [key: string]: OperationErrorValue;
}

type OperationErrorValue = APIErrorMetadataValue | APIError | TaskFailureError | OperationErrorRecord;

const isOperationErrorRecord = <T>(value: T): value is T & OperationErrorRecord => value !== null && value !== undefined && typeof value === 'object';

const isOperationErrorValue = <T>(value: T): value is T & OperationErrorValue => typeof value !== 'function';

const normalizeTaskId = <T>(value: T): string | null => {
    const normalized = toTrimmedString(value);
    return normalized ? normalized : null;
};

const normalizeErrorCode = <T>(value: T): number | null => {
    if (typeof value === 'number' && Number.isFinite(value) && Number.isInteger(value)) {
        return value;
    }
    if (typeof value === 'string' && value.trim()) {
        const parsed = Number.parseInt(value, 10);
        if (Number.isInteger(parsed)) {
            return parsed;
        }
    }
    return null;
};

const normalizeErrorMessage = <T>(value: T): string | null => {
    const normalized = toTrimmedString(value);
    return normalized ? normalized : null;
};

const readNestedTaskId = <T>(value: T): string | null => {
    if (!isOperationErrorRecord(value)) {
        return null;
    }
    const errorRecord = isOperationErrorRecord(value['error']) ? value['error'] : null;
    const detailsRecord = errorRecord && isOperationErrorRecord(errorRecord['details']) ? errorRecord['details'] : null;
    return normalizeTaskId(detailsRecord ? detailsRecord['task_id'] : null);
};

class TaskFailureError extends Error {
    readonly taskId: string | null;
    readonly status: string | null;
    readonly code: string | null;
    readonly errorCode: number | null;
    readonly errorMessage: string | null;
    readonly errorType: string | null;
    readonly payload?: OperationErrorValue;

    constructor(message: string, metadata: TaskFailureMetadata = {}) {
        super(message || 'Task failed');
        this.name = 'TaskFailureError';
        this.taskId = normalizeTaskId(metadata.taskId);
        this.status = normalizeErrorMessage(metadata.status);
        this.code = normalizeErrorMessage(metadata.code);
        this.errorCode = normalizeErrorCode(metadata.errorCode);
        this.errorMessage = normalizeErrorMessage(metadata.errorMessage);
        this.errorType = normalizeErrorMessage(metadata.errorType);
        if (metadata.payload !== undefined) {
            this.payload = metadata.payload;
        }
    }
}

const isOfflinePolicyCode = (code: string | null): boolean => code === 'offline_mode' || code === 'network_policy_violation';

const isOfflinePolicyStatus = (status: number | null, code: string | null): boolean => status === 423 && code !== 'file_in_use';

const isOfflinePolicyMessage = (message: string): boolean => {
    const normalizedMessage = toTrimmedLower(message);
    return normalizedMessage.includes('stay_offline');
};

const isDiskSpaceFailure = (code: string | null, ...statuses: (number | null)[]): boolean => code === 'insufficient_disk_space' || (code === null && statuses.includes(507));

const normalizeOperationError = <T>(value: T): NormalizedOperationError | null => {
    if (value instanceof APIError) {
        const taskId = normalizeTaskId(value.taskId) || readNestedTaskId(value.payload);
        const code = normalizeErrorMessage(value.code);
        const message = normalizeErrorMessage(value.message) || normalizeErrorMessage(value.detail) || 'Request failed';
        const status = normalizeErrorCode(value.status);
        const isOfflinePolicy = isOfflinePolicyCode(code) || isOfflinePolicyStatus(status, code) || isOfflinePolicyMessage(message);
        const isInsufficientDiskSpace = isDiskSpaceFailure(code, status);
        return {
            taskId,
            terminalTaskId: null,
            code,
            status,
            message,
            errorCode: status,
            errorMessage: normalizeErrorMessage(value.message),
            isOfflinePolicy,
            isInsufficientDiskSpace
        };
    }
    if (value instanceof TaskFailureError) {
        const code = normalizeErrorMessage(value.code) || normalizeErrorMessage(value.errorType);
        const errorCode = normalizeErrorCode(value.errorCode);
        const errorMessage = normalizeErrorMessage(value.errorMessage);
        const message = normalizeErrorMessage(value.message) || errorMessage || 'Task failed';
        return {
            taskId: normalizeTaskId(value.taskId),
            terminalTaskId: normalizeTaskId(value.taskId),
            code,
            status: null,
            message,
            errorCode,
            errorMessage,
            isOfflinePolicy: isOfflinePolicyCode(code) || isOfflinePolicyStatus(errorCode, code) || isOfflinePolicyMessage(message),
            isInsufficientDiskSpace: isDiskSpaceFailure(code, errorCode)
        };
    }
    if (!isOperationErrorRecord(value)) {
        return null;
    }
    const errorRecord = isOperationErrorRecord(value['error']) ? value['error'] : null;
    const taskId = normalizeTaskId(value['task_id']) || normalizeTaskId(value['taskId']) || readNestedTaskId(value);
    const code = normalizeErrorMessage(value['code']) || normalizeErrorMessage(value['error_type']) || normalizeErrorMessage(value['errorType']) || normalizeErrorMessage(errorRecord ? errorRecord['type'] : null);
    const errorCode = normalizeErrorCode(value['error_code']) ?? normalizeErrorCode(value['errorCode']);
    const errorMessage = normalizeErrorMessage(value['error_message']) || normalizeErrorMessage(value['errorMessage']);
    const message = normalizeErrorMessage(value['message']) || errorMessage || normalizeErrorMessage(errorRecord ? errorRecord['message'] : null) || normalizeErrorMessage(value['error']) || 'Operation failed';
    const status = normalizeErrorCode(value['status']);
    const isOfflinePolicy = isOfflinePolicyCode(code) || isOfflinePolicyStatus(errorCode, code) || isOfflinePolicyStatus(status, code) || isOfflinePolicyMessage(message);
    const isInsufficientDiskSpace = isDiskSpaceFailure(code, errorCode, status);
    return {
        taskId,
        terminalTaskId: isTerminalTaskStatus(normalizeErrorMessage(value['status'])) ? taskId : null,
        code,
        status,
        message,
        errorCode,
        errorMessage,
        isOfflinePolicy,
        isInsufficientDiskSpace
    };
};

const createTaskFailureError = <T>(payload: T, defaultMessage: string): TaskFailureError => {
    const normalized = normalizeOperationError(payload);
    const record = isOperationErrorRecord(payload) ? payload : null;
    const message = normalizeErrorMessage(record ? record['message'] : null) || normalizeErrorMessage(record ? record['error_message'] : null) || normalizeErrorMessage(record ? record['errorMessage'] : null) || toTrimmedString(defaultMessage) || 'Task failed';
    return new TaskFailureError(message, {
        taskId: normalized?.taskId ?? null,
        status: normalizeErrorMessage(record ? record['status'] : null),
        code: normalizeErrorMessage(record ? record['code'] : null),
        errorCode: normalized?.errorCode ?? null,
        errorMessage: normalized?.errorMessage ?? null,
        errorType: normalizeErrorMessage(record ? record['error_type'] : null) || normalizeErrorMessage(record ? record['errorType'] : null),
        payload: isOperationErrorValue(payload) ? payload : undefined
    });
};

export { TaskFailureError, createTaskFailureError, normalizeOperationError, normalizeTaskId, normalizeErrorMessage };
export type { NormalizedOperationError, TaskFailureMetadata };
