/* SoAI - Plugin download manager operations [frontend/assets/ts/features/plugins/modals/downloadmanager/operations.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { fetchSystemLimits } from '@core/api/systemLimitsService.ts';
import { pluginDownloadPath, pluginUploadPath } from '@core/api/endpoints/uiPaths.ts';
import { isNetworkError } from '@core/apiError.ts';
import { taskProgressPayloadToOperationProgress } from '@core/operationprogress/taskProgressAdapter.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { runCleanupStepCollectingFailure, throwCollectedCleanupFailures } from '@core/lifecycle/cleanup.ts';
import { resolvePluginDownloadAdmissionMessage } from '@core/plugins/packageErrorPresentation.ts';
import { getErrorReference } from '@core/errors/reference.ts';
import { isPresentationOwnerActive } from '@core/presentationOwner.ts';
import { requireUploadSizeWithinLimit } from '@core/errors/uploadSizeError.ts';
import { isAbortError, throwIfAborted } from '@core/errors/abort.ts';
import { i18n } from '@core/i18n/index.ts';
import { createMutationRequestId } from '@core/mutations/mutationIdentity.ts';
import { generateSecureId } from '@core/primitives/idGenerator.ts';
import { isAbsoluteHttpUrl, resolveHttpUrl } from '@core/security/public.ts';
import { parseAcceptedTaskId } from '@core/tasks/operationPayloads.ts';
import { settleTrackedTaskStream } from '@core/tasks/trackedTaskStream.ts';
import type { StreamActionHandle } from '@core/routing/pages/pagetypes/public.ts';
import type { JsonValue } from '@core/types/jsonValues.ts';
import { hasFunctionProperties, isPlainObject } from '@core/typeGuards.ts';
import { showOperationFailureNotification } from '@core/ui/notifications/operationFailure.ts';
import type { DownloadManagerHost, OperationMeta, ProgressReporter } from '@features/plugins/modals/downloadmanager/contracts.ts';

const isProgressReporter = <T>(value: T | JsonValue | null | undefined): value is T & ProgressReporter => {
    if (!isPlainObject(value)) {
        return false;
    }
    return hasFunctionProperties(value, ['update', 'remove', 'clear', 'destroy', 'hasActiveOperations']);
};

interface DownloadManagerProgressScope {
    modalId: string;
    host: DownloadManagerHost;
    getProgressReporter: () => ProgressReporter;
    setBusy: (isBusy: boolean) => void;
    isActive?: () => boolean;
    isCurrentPresentation?: () => boolean;
    onStream?: (key: string, stream: StreamActionHandle | null) => void;
}

interface InstallFromUrlOptions extends DownloadManagerProgressScope {
    url: string;
}

interface InstallTaskLifecycleOptions extends DownloadManagerProgressScope {
    source: 'url' | 'file';
    operationKey: string;
    failureMessage: string;
    acquireStream: () => Promise<StreamActionHandle>;
}

interface InstallFromManualFileOptions extends DownloadManagerProgressScope {
    file: File | null;
}

const executeInstallTaskLifecycle = async ({ host, modalId, getProgressReporter, setBusy, operationKey, failureMessage, source, acquireStream, isActive = () => true, isCurrentPresentation = () => true, onStream }: InstallTaskLifecycleOptions): Promise<void> => {
    let cancelled = false;
    let detached = false;
    let completionMessage = '';
    let isCompleteEvent = false;

    try {
        setBusy(true);
        const stream = await acquireStream();
        onStream?.(operationKey, stream);
        const settled = await settleTrackedTaskStream({
            tracker: host.execution.streams,
            stream,
            keyPrefix: operationKey,
            trackingKey: operationKey,
            failMessage: failureMessage
        });
        cancelled = settled.cancelled;
        detached = settled.detached;
        completionMessage = settled.message;
        isCompleteEvent = settled.isCompleteEvent;
        if (!cancelled && !detached && (settled.record?.['success'] !== true || settled.record['status'] !== 'completed')) {
            throw new Error('Plugin installation terminal outcome is unconfirmed');
        }
    } catch (error) {
        const runtimeError = ensureError(error);
        if (isAbortError(runtimeError)) {
            return;
        }
        if (!isActive() || !isPresentationOwnerActive(host.owner)) return;
        showOperationFailureNotification({
            error: runtimeError,
            notificationMessage: source === 'url' ? (resolvePluginDownloadAdmissionMessage(runtimeError) ?? `${i18n.t('plugins.errors.downloadStatusUnknown')} ${i18n.t('app.errors.reference', { reference: getErrorReference(runtimeError) })}`) : failureMessage,
            showNotification: (message, level): void => host.session.showNotification(message, level)
        });
        return;
    } finally {
        const cleanupFailures: Error[] = [];
        runCleanupStepCollectingFailure(() => onStream?.(operationKey, null), cleanupFailures);
        runCleanupStepCollectingFailure(() => host.execution.streams.release(operationKey, { cancel: false }), cleanupFailures);
        if (isActive()) runCleanupStepCollectingFailure(() => getProgressReporter().remove(operationKey), cleanupFailures);
        runCleanupStepCollectingFailure(() => setBusy(false), cleanupFailures);
        throwCollectedCleanupFailures(cleanupFailures);
    }

    if (cancelled || detached || !isActive() || !isPresentationOwnerActive(host.owner)) {
        return;
    }
    host.session.showNotification(completionMessage ? completionMessage : i18n.t('plugins.notifications.installSuccess'), isCompleteEvent ? 'download' : 'info');
    if (isCompleteEvent && isCurrentPresentation()) {
        host.view.modals.close(modalId);
    }
};

const installFromUrl = async ({ host, modalId, getProgressReporter, setBusy, url, isActive = () => true, isCurrentPresentation, onStream }: InstallFromUrlOptions): Promise<void> => {
    if (!url) {
        host.session.showNotification(i18n.t('plugins.notifications.enterUrl'), 'error');
        return;
    }

    if (!isAbsoluteHttpUrl(url) || resolveHttpUrl(url) === null) {
        host.session.showNotification(i18n.t('plugins.errors.downloadInvalidUrl'), 'error');
        return;
    }

    const downloadKey = generateSecureId({ prefix: 'plugin-download', separator: '-' });
    const loadingMessage = i18n.t('plugins.loading.installing');

    const handlers = host.execution.createStreamHandlers(downloadKey, loadingMessage, {
        onProgress: (data: JsonValue | null | undefined): void => {
            if (isActive()) getProgressReporter().update(downloadKey, taskProgressPayloadToOperationProgress(data));
        }
    });

    const operationMeta: OperationMeta = {
        type: 'plugin-download',
        pluginName: url,
        url,
        source: 'url'
    };

    await executeInstallTaskLifecycle({
        host,
        modalId,
        getProgressReporter,
        setBusy,
        isActive,
        ...(onStream ? { onStream } : {}),
        ...(isCurrentPresentation ? { isCurrentPresentation } : {}),
        operationKey: downloadKey,
        source: 'url',
        failureMessage: i18n.t('plugins.notifications.installFailed'),
        acquireStream: () =>
            host.execution.startTaskAction(pluginDownloadPath(), {
                method: 'POST',
                body: { url },
                handlers,
                operation: operationMeta
            })
    });
};

const installFromFile = async ({ host, modalId, file, getProgressReporter, setBusy, isActive = () => true, isCurrentPresentation, onStream }: InstallFromManualFileOptions): Promise<void> => {
    if (!file) {
        host.session.showNotification(i18n.t('plugins.notifications.selectFile'), 'error');
        return;
    }

    const uploadKey = generateSecureId({ prefix: 'plugin-upload', separator: '-' });
    const uploadMessage = i18n.t('taskManager.badges.pluginUpload');

    const handlers = host.execution.createStreamHandlers(uploadKey, uploadMessage, {
        onProgress: (data: JsonValue | null | undefined): void => {
            if (isActive()) getProgressReporter().update(uploadKey, taskProgressPayloadToOperationProgress(data));
        }
    });
    const taskId = createMutationRequestId();
    const operationMeta: OperationMeta = {
        type: 'plugin-upload',
        pluginName: file.name,
        url: '',
        source: 'file',
        operationKey: uploadKey,
        requestId: taskId
    };
    const uploadController = new AbortController();
    let uploadBodyTransferred = false;
    let cancellationRequested = false;

    const trackUploadTask = (): StreamActionHandle => {
        const stream = host.execution.trackAcceptedTask(taskId, {
            handlers,
            operation: operationMeta
        });
        if (cancellationRequested) {
            stream.abort();
        }
        return stream;
    };

    await executeInstallTaskLifecycle({
        host,
        modalId,
        getProgressReporter,
        setBusy,
        isActive,
        ...(onStream ? { onStream } : {}),
        ...(isCurrentPresentation ? { isCurrentPresentation } : {}),
        operationKey: uploadKey,
        source: 'file',
        failureMessage: i18n.t('plugins.notifications.uploadFailed'),
        acquireStream: async (): Promise<StreamActionHandle> => {
            getProgressReporter().update(uploadKey, {
                progress: 0,
                message: uploadMessage,
                state: 'downloading'
            });
            host.execution.streams.track(uploadKey, {
                abort: (): void => {
                    cancellationRequested = true;
                    if (!uploadBodyTransferred) {
                        uploadController.abort();
                    }
                }
            });
            try {
                const limits = await fetchSystemLimits({ fresh: true });
                throwIfAborted(uploadController.signal);
                requireUploadSizeWithinLimit(file, limits.maxFileUploadBytes);
                const result = await host.execution.api.uploadFile(
                    pluginUploadPath(),
                    file,
                    {},
                    {
                        signal: uploadController.signal,
                        query: { 'task_id': taskId },
                        onUploadProgress: (progress): void => {
                            if (progress.percent === 100) {
                                uploadBodyTransferred = true;
                            }
                            if (isActive())
                                getProgressReporter().update(uploadKey, {
                                    progress: progress.percent ?? 0,
                                    message: uploadMessage,
                                    state: 'downloading'
                                });
                        }
                    }
                );
                const acceptedTaskId = parseAcceptedTaskId(result, 'Plugin upload response');
                if (acceptedTaskId !== taskId) {
                    throw new Error('Plugin upload response task identity mismatch');
                }
                return trackUploadTask();
            } catch (error) {
                const runtimeError = ensureError(error);
                if (!uploadBodyTransferred || !isNetworkError(runtimeError)) {
                    throw runtimeError;
                }
                return trackUploadTask();
            }
        }
    });
};

export { installFromFile, installFromUrl, isProgressReporter };
