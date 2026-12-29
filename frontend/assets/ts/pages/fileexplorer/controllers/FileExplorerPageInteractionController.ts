/* SoAI - File explorer page control layer interaction controller [frontend/assets/ts/pages/fileexplorer/controllers/FileExplorerPageInteractionController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { PresentationOwner } from '@core/routing/router/types.ts';
import { i18n } from '@core/i18n/index.ts';
import { shouldToggleSelectionForClick } from '@core/selection/clickGesture.ts';
import type { ModalPresenterApi } from '@core/modals/modalPresenter.ts';
import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import { ResourceTracker } from '@core/resourcetracker/service.ts';
import type { NotificationType } from '@core/ui/notifications/notifications.ts';
import { FILE_EXPLORER_ACTION_COPY_HERE, FILE_EXPLORER_ACTION_MODE_CANCEL, FILE_EXPLORER_ACTION_MOVE_HERE, FILE_EXPLORER_ACTION_NEW_ENTRY, FILE_EXPLORER_ACTION_REFRESH, FILE_EXPLORER_ACTION_ROW_OPEN, FILE_EXPLORER_ACTION_SELECT_ALL, FILE_EXPLORER_ACTION_SELECT_ROW, FILE_EXPLORER_ACTION_SORT, FILE_EXPLORER_ACTION_TASK_PANEL_TOGGLE, FILE_EXPLORER_ACTION_TOGGLE_VIEW_MODE, FILE_EXPLORER_ACTION_UPLOAD_FILES, isFileExplorerChangeActionId, isFileExplorerClickActionId } from '@features/fileexplorer/public.ts';
import type { FileExplorerCommandsController } from '@pages/fileexplorer/controllers/FileExplorerCommandsController.ts';
import type { FileExplorerBatchController } from '@pages/fileexplorer/controllers/FileExplorerBatchController.ts';
import type { FileExplorerDataController } from '@pages/fileexplorer/controllers/FileExplorerDataController.ts';
import type { FileExplorerOperationsController } from '@pages/fileexplorer/controllers/FileExplorerOperationsController.ts';
import type { FileBrowserNavigationHistory } from '@core/fileexplorerbrowser/navigationHistory.ts';
import { toVirtualPath } from '@core/fileexplorerbrowser/paths.ts';
import { bindFileBrowserRowSelection } from '@core/fileexplorerbrowser/rowSelectionGesture.ts';
import { FileExplorerNewEntryController } from '@pages/fileexplorer/controllers/FileExplorerNewEntryController.ts';
import type { FileExplorerContentPreviewModalController } from '@pages/fileexplorer/controllers/FileExplorerContentPreviewModalController.ts';
import { FileExplorerSelectionInteractionController } from '@pages/fileexplorer/controllers/FileExplorerSelectionInteractionController.ts';
import type { FileExplorerTaskProgressController } from '@pages/fileexplorer/controllers/FileExplorerTaskProgressController.ts';
import type { FileBrowserViewMode } from '@core/fileexplorerbrowser/viewMode.ts';
import type { FileExplorerSelectionModel } from '@pages/fileexplorer/state/FileExplorerSelectionState.ts';
import type { FileExplorerControllerHost } from '@pages/fileexplorer/types.ts';

interface FileExplorerPageInteractionHost {
    readonly owner: PresentationOwner;
    showNotification: (message: string, type: NotificationType) => void;
    handleError: FileExplorerControllerHost['handleError'];
    requireHTMLElement: (selector: string, context?: HTMLElement) => HTMLElement;
    modalPresenter: ModalPresenterApi;
    runUiTask: (operation: string, task: () => Promise<void> | void) => Promise<void>;
}

const FILE_PREVIEW_LOADING_DELAY_MS = 250;

class FileExplorerPageInteractionController {
    readonly #host: FileExplorerPageInteractionHost;
    readonly #data: FileExplorerDataController;
    readonly #selection: FileExplorerSelectionModel;
    readonly #operations: FileExplorerOperationsController;
    readonly #batch: FileExplorerBatchController;
    readonly #commands: FileExplorerCommandsController;
    readonly #taskProgress: FileExplorerTaskProgressController;
    readonly #contentPreviewModal: FileExplorerContentPreviewModalController;
    readonly #viewMode: FileBrowserViewMode;
    readonly #navigationHistory: FileBrowserNavigationHistory<string>;
    readonly #selectionInteraction: FileExplorerSelectionInteractionController;
    readonly #newEntry: FileExplorerNewEntryController;
    readonly #resources = new ResourceTracker();
    #fileOpenSequence = 0;
    #loadingFileRow: HTMLElement | null = null;
    #disposed = false;

    constructor(dependencies: { host: FileExplorerPageInteractionHost; data: FileExplorerDataController; selection: FileExplorerSelectionModel; operations: FileExplorerOperationsController; batch: FileExplorerBatchController; commands: FileExplorerCommandsController; taskProgress: FileExplorerTaskProgressController; contentPreviewModal: FileExplorerContentPreviewModalController; viewMode: FileBrowserViewMode; navigationHistory: FileBrowserNavigationHistory<string> }) {
        this.#host = dependencies.host;
        this.#data = dependencies.data;
        this.#selection = dependencies.selection;
        this.#operations = dependencies.operations;
        this.#batch = dependencies.batch;
        this.#commands = dependencies.commands;
        this.#taskProgress = dependencies.taskProgress;
        this.#contentPreviewModal = dependencies.contentPreviewModal;
        this.#viewMode = dependencies.viewMode;
        this.#navigationHistory = dependencies.navigationHistory;
        this.#selectionInteraction = new FileExplorerSelectionInteractionController({
            host: dependencies.host,
            data: dependencies.data,
            selection: dependencies.selection,
            operations: dependencies.operations,
            batch: dependencies.batch,
            taskProgress: dependencies.taskProgress,
            commands: dependencies.commands
        });
        this.#newEntry = new FileExplorerNewEntryController({
            owner: this.#host.owner,
            contentPreviewModal: dependencies.contentPreviewModal,
            operations: dependencies.operations,
            getCurrentPath: () => dependencies.data.getCurrentPath(),
            isDisposed: () => this.#disposed
        });
    }

    destroy(): void {
        this.#disposed = true;
        this.#fileOpenSequence += 1;
        this.#resources.cleanup();
        this.#clearFilePreviewLoading();
        this.#selectionInteraction.dispose();
    }

    bindRowSelection(root: HTMLElement, signal: AbortSignal, clearHighlight: () => void): void {
        bindFileBrowserRowSelection({
            root,
            signal,
            rowAction: FILE_EXPLORER_ACTION_ROW_OPEN,
            canSelect: (row) => !this.#disposed && this.#commands.transferMode === null && this.#data.hasListedEntry(row.dataset['path']),
            select: (row) => {
                clearHighlight();
                this.#selection.setPathSelected(this.#requirePathData(row), true);
            }
        });
    }

    dispatchRootClick(action: string, actionElement: HTMLElement, event: Event | null = null): void {
        if (this.#disposed) return;
        if (!isFileExplorerClickActionId(action)) return;
        terminateHandledPromise(this.#runAction(`click:${action}`, async () => this.#handleClick(action, actionElement, event)));
    }

    dispatchRootChange(action: string, actionElement: HTMLElement): void {
        if (this.#disposed) return;
        if (!isFileExplorerChangeActionId(action)) return;
        terminateHandledPromise(this.#runAction(`change:${action}`, async () => this.#handleChange(action, actionElement)));
    }

    async #handleClick(action: string, actionElement: HTMLElement, event: Event | null): Promise<void> {
        if (this.#disposed) return;
        if (action === FILE_EXPLORER_ACTION_TOGGLE_VIEW_MODE) {
            this.#viewMode.toggle();
            return;
        }
        if (action === FILE_EXPLORER_ACTION_REFRESH) {
            const refreshed = await this.#data.refreshList();
            if (this.#disposed || !refreshed) return;
            this.#host.showNotification(i18n.t('common.notifications.refreshCompleted'), 'refresh');
            return;
        }
        if (action === FILE_EXPLORER_ACTION_SORT) {
            const column = actionElement.dataset['sort'];
            if (!column) {
                throw new Error('Sort action element is missing required data-sort attribute');
            }
            await this.#data.sort(column);
            return;
        }
        if (action === FILE_EXPLORER_ACTION_ROW_OPEN) {
            const path = this.#requirePathData(actionElement);
            if (this.#commands.transferMode === null && actionElement.dataset['parentRow'] !== '1' && this.#selection.view().isModeActive && this.#data.hasListedEntry(path)) {
                const selected = this.#selection.isPathSelected(path);
                if (shouldToggleSelectionForClick(event, selected)) this.#selection.setPathSelected(path, !selected);
                return;
            }
            if (actionElement.dataset['directory'] === '1') {
                await this.#navigationHistory.navigate(toVirtualPath(path));
                return;
            }
            await this.#openFilePreview(path, actionElement);
            return;
        }
        if (action === FILE_EXPLORER_ACTION_TASK_PANEL_TOGGLE) {
            this.#taskProgress.toggleExpanded();
            return;
        }
        if (action === FILE_EXPLORER_ACTION_MODE_CANCEL) {
            this.#commands.exitTransferMode();
            return;
        }
        if (await this.#selectionInteraction.handleClick(action)) {
            return;
        }
        if (action === FILE_EXPLORER_ACTION_COPY_HERE || action === FILE_EXPLORER_ACTION_MOVE_HERE) {
            await this.#submitTransfer(action === FILE_EXPLORER_ACTION_MOVE_HERE);
            return;
        }
    }

    async #submitTransfer(isMove: boolean): Promise<void> {
        const mode = this.#commands.transferMode;
        const sources = this.#commands.transferSources;
        const destination = this.#data.getCurrentPath();
        const taskId = await this.#batch.batchTransferTask(isMove ? 'move' : 'copy', sources, destination);
        if (this.#disposed) return;
        if (taskId) {
            this.#taskProgress.trackTask(taskId, isMove ? i18n.t('fileExplorer.taskPanel.move') : i18n.t('fileExplorer.taskPanel.copy'));
        }
        if (this.#commands.transferMode === mode && this.#commands.transferSources === sources) {
            this.#commands.exitTransferMode();
        }
    }

    async #handleChange(action: string, actionElement: HTMLElement): Promise<void> {
        if (this.#disposed) return;
        if (action === FILE_EXPLORER_ACTION_SELECT_ALL) {
            if (!(actionElement instanceof HTMLInputElement)) {
                throw new TypeError('Select-all action requires checkbox input');
            }
            if (actionElement.checked) {
                this.#selection.selectAll();
            } else {
                this.#selection.deselectAll();
            }
            return;
        }
        if (action === FILE_EXPLORER_ACTION_SELECT_ROW) {
            if (!(actionElement instanceof HTMLInputElement)) {
                throw new TypeError('Row select action requires checkbox input');
            }
            this.#selection.setPathSelected(this.#requirePathData(actionElement), actionElement.checked);
            return;
        }
        if (action === FILE_EXPLORER_ACTION_NEW_ENTRY) {
            if (!(actionElement instanceof HTMLSelectElement)) {
                throw new TypeError('New entry action requires a select control');
            }
            await this.#newEntry.run(actionElement);
            return;
        }
        if (action === FILE_EXPLORER_ACTION_UPLOAD_FILES) {
            if (!(actionElement instanceof HTMLInputElement)) {
                throw new TypeError('Upload action requires file input');
            }
            if (actionElement.files && actionElement.files.length > 0) {
                await this.#operations.uploadFiles(actionElement.files);
            }
            if (this.#disposed) return;
            actionElement.value = '';
            return;
        }
    }

    #requirePathData(element: HTMLElement): string {
        const value = element.dataset['path'];
        if (!value || !value.trim()) {
            const action = element.dataset['action'];
            if (!action || !action.trim()) {
                throw new Error('Missing data-path and action on file explorer control');
            }
            throw new Error(`Missing data-path for action ${action}`);
        }
        return value;
    }

    async #openFilePreview(path: string, row: HTMLElement): Promise<void> {
        this.#clearFilePreviewLoading();
        const sequence = ++this.#fileOpenSequence;
        const loadingTimerId = this.#resources.setTimeout(() => {
            if (this.#disposed || this.#fileOpenSequence !== sequence) {
                return;
            }
            row.dataset['filePreviewLoading'] = 'true';
            row.setAttribute('aria-busy', 'true');
            this.#loadingFileRow = row;
        }, FILE_PREVIEW_LOADING_DELAY_MS);
        try {
            await this.#contentPreviewModal.show(path);
        } finally {
            this.#resources.clearTimeout(loadingTimerId);
            if (this.#fileOpenSequence === sequence) {
                this.#clearFilePreviewLoading();
            }
        }
    }

    #clearFilePreviewLoading(): void {
        if (!this.#loadingFileRow) {
            return;
        }
        delete this.#loadingFileRow.dataset['filePreviewLoading'];
        this.#loadingFileRow.removeAttribute('aria-busy');
        this.#loadingFileRow = null;
    }

    async #runAction(operation: string, task: () => Promise<void> | void): Promise<void> {
        if (this.#disposed) return;
        await this.#host.runUiTask(`fileExplorer:${operation}`, async () => {
            if (this.#disposed) return;
            await task();
        });
    }
}
export { FileExplorerPageInteractionController };
