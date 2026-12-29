/* SoAI - Models feature model download operations [frontend/assets/ts/features/models/downloads/modelDownloadOperations.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { ensureError } from '@core/errors/coerce.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { i18n } from '@core/i18n/index.ts';
import { toTrimmedString } from '@core/normalize.ts';
import type { PendingTaskOperation, PendingTaskOperationSource } from '@core/tasks/operationpanel/service.ts';
import { requireTaskOperationsApi } from '@core/tasks/serviceAccess.ts';
import type { TaskOperationEntry } from '@core/tasks/protocols.ts';
import { MODEL_DOWNLOAD_OPERATION_FILTER, MODEL_DOWNLOAD_OPERATION_TYPE } from '@features/models/modelDownloadOperation.ts';

interface ModelDownloadRequestSignature {
    plugin?: string | undefined;
    modelId?: string | undefined;
    universalId?: string | undefined;
    quantization?: string | undefined;
}

interface ModelDownloadReservation {
    readonly signature: string;
    readonly runId: string | null;
    readonly presentation: TaskOperationEntry;
    taskId: string | null;
    presented: boolean;
}

type ModelDownloadAdmission = { status: 'admitted'; acknowledge: (taskId: string) => void; release: () => void } | { status: 'rejected'; reason: 'max_concurrent' | 'already_downloading' };

const MAX_CONCURRENT_MODEL_DOWNLOADS = 5;

const reservations = new Set<ModelDownloadReservation>();
const reservationListeners = new Set<() => void>();

const notifyReservationListeners = (): void => {
    for (const listener of reservationListeners) {
        try {
            listener();
        } catch (error) {
            errorHandler.error('ModelDownload', 'Download reservation listener failed', ensureError(error));
        }
    }
};

const buildRequestSignature = (request: ModelDownloadRequestSignature): string => {
    const universalId = toTrimmedString(request.universalId).toLowerCase();
    const reference = toTrimmedString(request.quantization);
    return JSON.stringify(universalId ? [universalId, reference] : [toTrimmedString(request.plugin).toLowerCase(), toTrimmedString(request.modelId).toLowerCase(), reference]);
};

const buildOperationSignature = (operation: TaskOperationEntry): string => {
    const meta = operation.meta ?? {};
    return buildRequestSignature({
        universalId: toTrimmedString(meta['universalId']),
        plugin: toTrimmedString(meta['plugin'] ?? meta['pluginName']),
        modelId: toTrimmedString(meta['modelId']),
        quantization: toTrimmedString(meta['quantization'])
    });
};

const getActiveModelDownloadOperations = (): TaskOperationEntry[] => requireTaskOperationsApi().getOperations(MODEL_DOWNLOAD_OPERATION_FILTER);

const operationMatchesRequest = (operation: TaskOperationEntry, request: ModelDownloadRequestSignature): boolean => {
    const requestSignature = buildRequestSignature(request);
    return Boolean(requestSignature) && buildOperationSignature(operation) === requestSignature;
};

const findActiveModelDownloadOperation = (request: ModelDownloadRequestSignature): TaskOperationEntry | null => getActiveModelDownloadOperations().find((operation) => operationMatchesRequest(operation, request)) ?? null;

const reservationOwnsOperation = (reservation: ModelDownloadReservation, operation: TaskOperationEntry): boolean => {
    if (reservation.taskId !== null) return operation.id === reservation.taskId;
    if (reservation.runId !== null) return toTrimmedString(operation.meta?.['runId']) === reservation.runId;
    return buildOperationSignature(operation) === reservation.signature;
};

const countActiveModelDownloads = (): number => {
    const operations = getActiveModelDownloadOperations();
    let pendingCount = 0;
    for (const reservation of reservations) {
        if (!operations.some((operation) => reservationOwnsOperation(reservation, operation))) {
            pendingCount += 1;
        }
    }
    return operations.length + pendingCount;
};

const admitModelDownload = (request: ModelDownloadRequestSignature, runId: string | null): ModelDownloadAdmission => {
    if (countActiveModelDownloads() >= MAX_CONCURRENT_MODEL_DOWNLOADS) {
        return { status: 'rejected', reason: 'max_concurrent' };
    }
    const signature = buildRequestSignature(request);
    if ([...reservations].some((reservation) => reservation.signature === signature) || findActiveModelDownloadOperation(request) !== null) {
        return { status: 'rejected', reason: 'already_downloading' };
    }
    const reservation: ModelDownloadReservation = {
        signature,
        runId,
        presentation: { id: runId ?? signature, type: MODEL_DOWNLOAD_OPERATION_TYPE, meta: { modelId: toTrimmedString(request.modelId), universalId: toTrimmedString(request.universalId), quantization: toTrimmedString(request.quantization) } },
        taskId: null,
        presented: false
    };
    reservations.add(reservation);
    notifyReservationListeners();
    return {
        status: 'admitted',
        acknowledge: (taskId: string): void => {
            if (!reservations.has(reservation) || reservation.taskId !== null) return;
            reservation.taskId = taskId;
            notifyReservationListeners();
        },
        release: (): void => {
            if (!reservations.delete(reservation)) return;
            notifyReservationListeners();
        }
    };
};

const modelDownloadPendingOperations: PendingTaskOperationSource = Object.freeze({
    getPendingOperations: (): readonly PendingTaskOperation[] => [...reservations].flatMap((reservation) => (reservation.runId === null ? [] : [{ runId: reservation.runId, taskId: reservation.taskId, operation: reservation.presentation, details: i18n.t('models.loading.preparingDownload'), presented: reservation.presented }])),
    markPresented: (runId: string): void => {
        for (const reservation of reservations) {
            if (reservation.runId === runId) reservation.presented = true;
        }
    },
    subscribe: (listener: () => void): (() => void) => {
        reservationListeners.add(listener);
        return (): void => {
            reservationListeners.delete(listener);
        };
    }
});

export { admitModelDownload, buildRequestSignature, countActiveModelDownloads, findActiveModelDownloadOperation, getActiveModelDownloadOperations, modelDownloadPendingOperations, operationMatchesRequest };
export type { ModelDownloadAdmission, ModelDownloadRequestSignature };
