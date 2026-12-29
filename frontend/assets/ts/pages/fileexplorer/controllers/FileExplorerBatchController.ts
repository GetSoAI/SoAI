/* SoAI - File Explorer batch task controller [frontend/assets/ts/pages/fileexplorer/controllers/FileExplorerBatchController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isFileExplorerOperationActive, requireFileExplorerOperation } from '@pages/fileexplorer/guards/fileExplorerOperationAdmissionDomain.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { isAbortError } from '@core/errors/abort.ts';
import { toVirtualPath } from '@core/fileexplorerbrowser/paths.ts';
import { i18n } from '@core/i18n/index.ts';
import { hasHandledOperationTask } from '@core/operationErrorNotifier.ts';
import { requireDialogsService } from '@core/ui/modals/dialogs/service.ts';
import { reportFileExplorerOperationFailure } from '@pages/fileexplorer/controllers/fileExplorerHttpErrorController.ts';
import type { FileExplorerControllerHost, FileExplorerSelectionProvider } from '@pages/fileexplorer/types.ts';
import { ResourceTracker } from '@core/resourcetracker/service.ts';
import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import { isJsonObject, type JsonObject } from '@core/types/jsonValues.ts';
import type { FileExplorerSelectionCapture, FileExplorerSelectionModel } from '@pages/fileexplorer/state/FileExplorerSelectionState.ts';

class FileExplorerBatchController {
    #host: FileExplorerControllerHost;
    #selection: FileExplorerSelectionProvider;
    readonly #selectionModel: FileExplorerSelectionModel;
    readonly #waitForBatchTask: (taskId: string, signal: AbortSignal) => Promise<JsonObject | null>;
    readonly #resources = new ResourceTracker();
    #disposed = false;

    constructor(dependencies: { host: FileExplorerControllerHost; selection: FileExplorerSelectionProvider; selectionModel: FileExplorerSelectionModel; waitForBatchTask: (taskId: string, signal: AbortSignal) => Promise<JsonObject | null> }) {
        this.#host = dependencies.host;
        this.#selection = dependencies.selection;
        this.#selectionModel = dependencies.selectionModel;
        this.#waitForBatchTask = dependencies.waitForBatchTask;
    }

    destroy(): void {
        this.#disposed = true;
        this.#resources.cleanup();
    }

    async batchDeleteTask(paths: readonly string[]): Promise<string | null> {
        try {
            this.#requireActive();
            const normalized = paths.map((path) => toVirtualPath(path));
            const deletion = this.#selectionModel.captureSelection(normalized);
            if (normalized.length <= 0) {
                this.#host.showNotification(i18n.t('fileExplorer.errors.selectionRequired'), 'error');
                return null;
            }
            const confirmed = await requireDialogsService().showConfirmation({
                owner: this.#host.owner,
                title: i18n.t('fileExplorer.confirmations.batchDeleteTitle'),
                message: i18n.t('fileExplorer.confirmations.batchDeleteMessage', { count: i18n.formatNumber(normalized.length) }),
                irreversible: true,
                confirmText: i18n.t('fileExplorer.confirmations.confirmDelete'),
                cancelText: i18n.t('common.cancel'),
                variant: 'delete'
            });
            if (!confirmed) return null;
            this.#requireActive();
            const payload = await this.#host.api.batchDeleteTask(normalized);
            if (!isFileExplorerOperationActive(this.#host, this.#disposed)) return null;
            const taskId = payload.taskId;
            this.#host.showNotification(i18n.t('fileExplorer.notifications.taskStarted', { taskId: taskId }), 'info');
            terminateHandledPromise(this.#watchDeletion(taskId, deletion));
            return taskId;
        } catch (error) {
            if (!isFileExplorerOperationActive(this.#host, this.#disposed)) return null;
            const runtimeError = ensureError(error);
            reportFileExplorerOperationFailure(this.#host, runtimeError, 'File Explorer batch delete failed');
            throw runtimeError;
        }
    }

    async batchTransferTask(operation: 'copy' | 'move', paths: readonly string[], destinationDir: string): Promise<string | null> {
        try {
            this.#requireActive();
            const normalized = paths.map((path) => toVirtualPath(path));
            if (normalized.length <= 0) {
                this.#host.showNotification(i18n.t('fileExplorer.errors.selectionRequired'), 'error');
                return null;
            }
            const destination = toVirtualPath(destinationDir);
            if (operation === 'move') {
                const confirmed = await requireDialogsService().showConfirmation({
                    owner: this.#host.owner,
                    title: i18n.t('fileExplorer.confirmations.batchMoveTitle'),
                    message: i18n.t('fileExplorer.confirmations.batchMoveMessage', {
                        count: normalized.length,
                        destination
                    }),
                    confirmText: i18n.t('fileExplorer.confirmations.confirmMove'),
                    cancelText: i18n.t('common.cancel'),
                    variant: 'warning'
                });
                if (!confirmed) return null;
                this.#requireActive();
            }
            const payload = operation === 'move' ? await this.#host.api.batchMoveTask(normalized, destination) : await this.#host.api.batchCopyTask(normalized, destination);
            if (!isFileExplorerOperationActive(this.#host, this.#disposed)) return null;
            const taskId = payload.taskId;
            this.#host.showNotification(i18n.t('fileExplorer.notifications.taskStarted', { taskId: taskId }), operation === 'move' ? 'info' : 'copy');
            this.#refreshSelection();
            terminateHandledPromise(this.#watchTransfer(taskId));
            return taskId;
        } catch (error) {
            if (!isFileExplorerOperationActive(this.#host, this.#disposed)) return null;
            const runtimeError = ensureError(error);
            reportFileExplorerOperationFailure(this.#host, runtimeError, operation === 'move' ? 'File Explorer batch move failed' : 'File Explorer batch copy failed');
            throw runtimeError;
        }
    }

    #refreshSelection(): void {
        if (!isFileExplorerOperationActive(this.#host, this.#disposed)) return;
        void this.#selection.refresh().catch((error) => {
            if (!isFileExplorerOperationActive(this.#host, this.#disposed)) return;
            this.#host.handleError(ensureError(error), 'File Explorer refresh after task start failed', { notify: false });
        });
    }

    async #watchDeletion(taskId: string, deletion: FileExplorerSelectionCapture): Promise<void> {
        const controller = this.#resources.track(new AbortController(), (resource) => resource.abort());
        try {
            const result = await this.#waitForBatchTask(taskId, controller.signal);
            if (!isFileExplorerOperationActive(this.#host, this.#disposed) || controller.signal.aborted) return;
            const items = result?.['items'];
            if (!Array.isArray(items)) throw new Error('File deletion task omitted its per-item results');
            const deletedPaths: string[] = [];
            for (const item of items) {
                if (isJsonObject(item) && item['success'] === true && typeof item['path'] === 'string') {
                    deletedPaths.push(item['path']);
                }
            }
            this.#selectionModel.removeDeletedPaths(deletion, deletedPaths);
            if (deletedPaths.length < items.length && !hasHandledOperationTask(taskId)) {
                this.#host.showNotification(i18n.t('fileExplorer.errors.deleteIncomplete'), 'error');
            }
            try {
                await this.#selection.refresh();
            } catch (error) {
                if (isFileExplorerOperationActive(this.#host, this.#disposed) && !isAbortError(error)) {
                    this.#host.handleError(ensureError(error), 'File Explorer refresh after committed deletion failed', { notify: false });
                    this.#host.showNotification(i18n.t('fileExplorer.errors.changeRefreshFailed'), 'warning');
                }
            }
        } catch (error) {
            if (isFileExplorerOperationActive(this.#host, this.#disposed) && !isAbortError(error)) {
                reportFileExplorerOperationFailure(this.#host, ensureError(error), 'File Explorer deletion result reconciliation failed');
            }
        } finally {
            this.#resources.untrack(controller);
        }
    }

    async #watchTransfer(taskId: string): Promise<void> {
        const controller = this.#resources.track(new AbortController(), (resource) => resource.abort());
        try {
            const result = await this.#waitForBatchTask(taskId, controller.signal);
            if (!isFileExplorerOperationActive(this.#host, this.#disposed) || controller.signal.aborted) return;
            const failedCount = result?.['failed'];
            const everyItemTransferred = typeof failedCount === 'number' && failedCount <= 0;
            if (everyItemTransferred || hasHandledOperationTask(taskId)) return;
            this.#host.showNotification(i18n.t('fileExplorer.errors.transferIncomplete'), 'error');
        } catch (error) {
            if (isFileExplorerOperationActive(this.#host, this.#disposed) && !isAbortError(error)) {
                reportFileExplorerOperationFailure(this.#host, ensureError(error), 'File Explorer transfer result reconciliation failed');
            }
        } finally {
            this.#resources.untrack(controller);
        }
    }

    #requireActive(): void {
        requireFileExplorerOperation(this.#host, this.#disposed);
    }
}

export { FileExplorerBatchController };
