/* SoAI - Shared frontend operation error notifier [frontend/assets/ts/core/operationErrorNotifier.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { TaskFailureError, normalizeOperationError, normalizeTaskId, normalizeErrorMessage, type NormalizedOperationError } from '@core/errors/operationFailure.ts';
import type { StreamTaskRuntime } from '@core/realtime/streammanager/actions/service.ts';
import type { TaskTerminalEvent, TaskTerminalListener } from '@core/realtime/streammanager/types.ts';
import { showNotification } from '@core/ui/notifications/notifications.ts';
import { minutesToMs } from '@core/time/durations.ts';
import { i18n } from '@core/i18n/index.ts';
import { resolveSkillErrorMessage } from '@core/skills/errorPresentation.ts';
import { resolveOperationCauseMessage } from '@core/errors/operationCausePresentation.ts';
import { PAYLOAD_TOO_LARGE, resolveUploadSizeErrorMessage } from '@core/errors/uploadSizeError.ts';
import { readApiErrorDetail } from '@core/api/errorPayloads.ts';
import { readSpeechSetupReason } from '@core/speechsetup/failure.ts';
import { notifyObservedSpeechOutcome } from '@core/speechsetup/notifications.ts';
import { resolveObservedSpeechReason } from '@core/speechsetup/service.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { isJsonObject } from '@core/types/jsonValues.ts';

const HANDLED_TASK_TTL_MS = minutesToMs(10);
const HANDLED_ERROR_SIGNATURE_TTL_MS = 1500;
const handledTaskIds = new Map<string, number>();
const handledErrorSignatures = new Map<string, number>();

const pruneTimestampMap = (timestamps: Map<string, number>, ttlMs: number): void => {
    const now = Date.now();
    timestamps.forEach((timestamp, key) => {
        if (now - timestamp > ttlMs) {
            timestamps.delete(key);
        }
    });
    while (timestamps.size > 1024) {
        const oldest = timestamps.keys().next().value;
        if (oldest === undefined) break;
        timestamps.delete(oldest);
    }
};

const markHandledOperationTask = (taskId: string | null): void => {
    const normalizedTaskId = normalizeTaskId(taskId);
    if (!normalizedTaskId) {
        return;
    }
    pruneTimestampMap(handledTaskIds, HANDLED_TASK_TTL_MS);
    handledTaskIds.set(normalizedTaskId, Date.now());
};

const hasHandledOperationTask = (taskId: string | null): boolean => {
    const normalizedTaskId = normalizeTaskId(taskId);
    if (!normalizedTaskId) {
        return false;
    }
    pruneTimestampMap(handledTaskIds, HANDLED_TASK_TTL_MS);
    return handledTaskIds.has(normalizedTaskId);
};

const buildHandledErrorSignature = (normalized: NormalizedOperationError, publicMessage: string): string | null => {
    if (normalized.isInsufficientDiskSpace && normalized.taskId) {
        return `insufficient_disk_space:${normalized.taskId}`;
    }
    const message = normalizeErrorMessage(normalized.message);
    if (!message) {
        return null;
    }
    return `${normalized.code ?? ''}:${normalized.status ?? ''}:${normalized.errorCode ?? ''}:${message}:${publicMessage}`;
};

const markHandledOperationSignature = (signature: string | null): void => {
    if (!signature) {
        return;
    }
    pruneTimestampMap(handledErrorSignatures, HANDLED_ERROR_SIGNATURE_TTL_MS);
    handledErrorSignatures.set(signature, Date.now());
};

const hasHandledOperationSignature = (signature: string | null): boolean => {
    if (!signature) {
        return false;
    }
    pruneTimestampMap(handledErrorSignatures, HANDLED_ERROR_SIGNATURE_TTL_MS);
    return handledErrorSignatures.has(signature);
};

const isUploadSizeFailure = (normalized: NormalizedOperationError): boolean => normalized.code === PAYLOAD_TOO_LARGE || normalized.status === 413 || normalized.errorCode === 413;

const resolveNormalizedOperationCause = <T>(normalized: NormalizedOperationError | null, value: T): string | null => {
    const code = normalized?.code ?? null;
    if (code === PAYLOAD_TOO_LARGE) return resolveUploadSizeErrorMessage(value);
    return resolveSkillErrorMessage(code, value) ?? resolveOperationCauseMessage(code, value) ?? (normalized !== null && isUploadSizeFailure(normalized) ? resolveUploadSizeErrorMessage(value) : null);
};

const resolveHandledOperationCause = <T>(value: T): string | null => resolveNormalizedOperationCause(normalizeOperationError(value), value);

const notifyHandledOperationError = <T>(value: T): boolean => {
    const normalized = normalizeOperationError(value);
    const causeMessage = resolveNormalizedOperationCause(normalized, value);
    if (!normalized || (!causeMessage && !normalized.isInsufficientDiskSpace && !normalized.isOfflinePolicy)) {
        return false;
    }
    const message = normalizeErrorMessage(normalized.message);
    if (!message) {
        return false;
    }
    const presentationTaskId = isUploadSizeFailure(normalized) ? normalized.taskId : normalized.terminalTaskId;
    if (hasHandledOperationTask(presentationTaskId)) {
        return true;
    }
    const publicMessage = causeMessage ?? (normalized.isInsufficientDiskSpace ? i18n.t('common.errors.insufficientDiskSpace') : i18n.t('common.errors.offlinePolicy'));
    const signature = presentationTaskId && !normalized.isInsufficientDiskSpace ? null : buildHandledErrorSignature(normalized, publicMessage);
    if (hasHandledOperationSignature(signature)) {
        markHandledOperationTask(presentationTaskId);
        return true;
    }
    const markPresentation = (): void => {
        markHandledOperationTask(presentationTaskId);
        markHandledOperationSignature(signature);
    };
    const reportedSpeechReason = readSpeechSetupReason(readApiErrorDetail(value, 'reason'));
    const voiceSpeech = readApiErrorDetail(value, 'speech_scope') === 'voice';
    if (normalized.code === 'transcription_model_unavailable' && (reportedSpeechReason !== null || voiceSpeech)) {
        markPresentation();
        const selector = readApiErrorDetail(value, 'selector');
        const speechReason = resolveObservedSpeechReason(reportedSpeechReason, voiceSpeech ? 'voice' : 'media');
        void notifyObservedSpeechOutcome(publicMessage, normalized.terminalTaskId ?? signature ?? publicMessage, speechReason, typeof selector === 'string' ? selector : '', voiceSpeech ? 'voice' : 'media').catch((error) => errorHandler.warn('SpeechSetup', 'Speech setup notification could not be shown', ensureError(error)));
        return true;
    }
    if (normalized.code === 'text_to_speech_model_unavailable') {
        markPresentation();
        void notifyObservedSpeechOutcome(publicMessage, normalized.terminalTaskId ?? signature ?? publicMessage, resolveObservedSpeechReason(null, 'synthesis'), 'auto', 'synthesis').catch((error) => errorHandler.warn('SpeechSetup', 'Speech setup notification could not be shown', ensureError(error)));
        return true;
    }
    showNotification(publicMessage, 'error', 6000);
    markPresentation();
    return true;
};

class OperationErrorNotifier {
    readonly #tasks: Pick<StreamTaskRuntime, 'subscribeTerminalTasks'>;
    #unsubscribe: (() => void) | null = null;

    constructor(tasks: Pick<StreamTaskRuntime, 'subscribeTerminalTasks'>) {
        this.#tasks = tasks;
    }

    initialize(): void {
        if (this.#unsubscribe) {
            return;
        }
        const listener: TaskTerminalListener = (event: TaskTerminalEvent): void => {
            if (event.success) {
                const result = event['result'];
                if (isJsonObject(result) && Array.isArray(result['missing_capabilities']) && result['missing_capabilities'].includes('speech_to_text')) {
                    void notifyObservedSpeechOutcome(i18n.t('speechSetup.notTranscribedNotice'), event.taskId, null, 'auto', 'media', i18n.t('speechSetup.notTranscribedAskAdministrator')).catch((error) => errorHandler.warn('SpeechSetup', 'Speech setup notification could not be shown', ensureError(error)));
                }
                return;
            }
            notifyHandledOperationError(
                new TaskFailureError(event.message, {
                    taskId: event.taskId,
                    status: event.status,
                    errorCode: event.errorCode ?? null,
                    errorMessage: event.errorMessage ?? null,
                    errorType: event.errorType ?? null,
                    payload: event
                })
            );
        };
        this.#unsubscribe = this.#tasks.subscribeTerminalTasks(listener);
    }

    dispose(): void {
        if (!this.#unsubscribe) {
            return;
        }
        this.#unsubscribe();
        this.#unsubscribe = null;
    }
}

export { OperationErrorNotifier, hasHandledOperationTask, markHandledOperationTask, notifyHandledOperationError, resolveHandledOperationCause };
