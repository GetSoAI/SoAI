/* SoAI - Models feature shared model download run [frontend/assets/ts/features/models/downloads/modelDownloadRun.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isMutationAcceptanceRecoveryRequiredError } from '@core/realtime/streammanager/actions/mutationAcceptanceRecovery.ts';
import { isAbortError } from '@core/errors/abort.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { errorHandler } from '@core/errorHandler.ts';
import type { DownloadParameters } from '@core/modelactions/contracts.ts';
import { TaskFailureError, normalizeOperationError } from '@core/errors/operationFailure.ts';
import type { StreamActionHandle } from '@core/routing/pages/pagetypes/public.ts';
import { settleTrackedTaskStream, type TrackedTaskStreamTracker } from '@core/tasks/trackedTaskStream.ts';
import type { StreamActionHandlers } from '@core/types/streamTypes.ts';
import { admitModelDownload } from '@features/models/downloads/modelDownloadOperations.ts';
import { MODEL_DOWNLOAD_OPERATION_TYPE } from '@features/models/modelDownloadOperation.ts';
import { createWebSocketRunId } from '@core/websocketclient/runCorrelation.ts';
import { WEBSOCKET_MESSAGE_TYPES } from '@core/websocketEvents.ts';

interface ModelDownloadRunOptions {
    request: DownloadParameters;
    signal?: AbortSignal;
    startDownload: (request: DownloadParameters, options: { handlers: StreamActionHandlers; signal?: AbortSignal }) => Promise<StreamActionHandle>;
    handlers: StreamActionHandlers;
    tracker: TrackedTaskStreamTracker;
    failMessage: string;
    onAdmitted?: () => void;
    onStarted?: (stream: StreamActionHandle) => void;
    onAccepted?: (taskId: string) => void;
}

type ModelDownloadOutcome = { status: 'rejected'; reason: 'max_concurrent' | 'already_downloading' } | { status: 'finished'; isCompleteEvent: boolean; message: string; taskId: string | null } | { status: 'cancelled' | 'detached'; message: string } | { status: 'failed'; error: Error; insufficientDiskSpace: boolean };

const runModelDownload = async (options: ModelDownloadRunOptions): Promise<ModelDownloadOutcome> => {
    const runId = options.request.wizard === undefined ? createWebSocketRunId(`ws_${WEBSOCKET_MESSAGE_TYPES.MODEL_DOWNLOAD}`) : null;
    const admission = admitModelDownload(options.request, runId);
    if (admission.status === 'rejected') {
        return admission;
    }
    let acceptedTask: Promise<string | null> | null = null;
    try {
        options.onAdmitted?.();
        const stream = await options.startDownload(runId === null ? options.request : { ...options.request, runId }, { handlers: options.handlers, ...(options.signal === undefined ? {} : { signal: options.signal }) });
        acceptedTask =
            stream.accepted?.then(
                (taskId) => {
                    try {
                        admission.acknowledge(taskId);
                        options.onAccepted?.(taskId);
                    } catch (error) {
                        errorHandler.error('ModelDownload', 'Model download acceptance presentation failed', ensureError(error));
                    }
                    return taskId;
                },
                () => null
            ) ?? null;
        options.onStarted?.(stream);
        const settled = await settleTrackedTaskStream({
            tracker: options.tracker,
            stream,
            keyPrefix: MODEL_DOWNLOAD_OPERATION_TYPE,
            failMessage: options.failMessage
        });
        if (settled.cancelled) return { status: 'cancelled', message: settled.message };
        if (settled.detached) return { status: 'detached', message: settled.message };
        return { status: 'finished', isCompleteEvent: settled.isCompleteEvent, message: settled.message, taskId: acceptedTask ? await acceptedTask : (normalizeOperationError(settled.record)?.taskId ?? null) };
    } catch (error) {
        let runtimeError = ensureError(error);
        const taskId = acceptedTask ? await acceptedTask : null;
        if (runtimeError instanceof TaskFailureError && !runtimeError.taskId && taskId) {
            runtimeError = new TaskFailureError(runtimeError.message, {
                taskId,
                status: runtimeError.status,
                code: runtimeError.code,
                errorCode: runtimeError.errorCode,
                errorMessage: runtimeError.errorMessage,
                errorType: runtimeError.errorType,
                ...(runtimeError.payload === undefined ? {} : { payload: runtimeError.payload })
            });
        }
        if (isAbortError(runtimeError)) return { status: 'cancelled', message: '' };
        if (normalizeOperationError(runtimeError)?.code !== 'mutation_conflict' && !isMutationAcceptanceRecoveryRequiredError(runtimeError)) errorHandler.error('ModelDownload', 'Model download failed', runtimeError);
        return { status: 'failed', error: runtimeError, insufficientDiskSpace: normalizeOperationError(runtimeError)?.isInsufficientDiskSpace === true };
    } finally {
        admission.release();
    }
};

export { runModelDownload };
export type { ModelDownloadOutcome, ModelDownloadRunOptions };
