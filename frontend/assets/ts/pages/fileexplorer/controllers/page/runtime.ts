/* SoAI - File explorer page control layer runtime [frontend/assets/ts/pages/fileexplorer/controllers/page/runtime.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { minutesToMs } from '@core/time/durations.ts';
import { subscribeFileExplorerListingEvents } from '@pages/fileexplorer/realtime/events.ts';
import { buildSignalRequestOptions } from '@core/api/requestOptions.ts';
import { getEventHub } from '@core/environment/public.ts';
import { isPersistedPageHideEvent } from '@core/lifecycle/pageTermination.ts';
import { i18n } from '@core/i18n/index.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { runAsyncCleanupStepCollectingFailure, throwCollectedCleanupFailures } from '@core/lifecycle/cleanup.ts';
import { claimErrorReporting } from '@core/errors/reportingOwnership.ts';
import { parentVirtualPath, toVirtualPath } from '@core/fileexplorerbrowser/paths.ts';
import { consumeRepeatableDropdownSelection } from '@core/ui/dropdown/selectControl.ts';
import { normalizeSearchDisplayQuery } from '@core/search/searchQuery.ts';
import { getWebUiUserCancellationReason } from '@core/tasks/cancellationReasons.ts';
import { isFileExplorerApi } from '@pages/fileexplorer/guards/pageGuards.ts';
import { FileExplorerCommandsController } from '@pages/fileexplorer/controllers/FileExplorerCommandsController.ts';
import { FileExplorerBatchController } from '@pages/fileexplorer/controllers/FileExplorerBatchController.ts';
import { FileExplorerDataController } from '@pages/fileexplorer/controllers/FileExplorerDataController.ts';
import { FileExplorerOperationsController } from '@pages/fileexplorer/controllers/FileExplorerOperationsController.ts';
import { FileBrowserNavigationHistory } from '@core/fileexplorerbrowser/navigationHistory.ts';
import { FileExplorerPageInteractionController } from '@pages/fileexplorer/controllers/FileExplorerPageInteractionController.ts';
import { FileExplorerRecentUploadController } from '@pages/fileexplorer/controllers/FileExplorerRecentUploadController.ts';
import { FileExplorerContentPreviewModalController } from '@pages/fileexplorer/controllers/FileExplorerContentPreviewModalController.ts';
import { FileExplorerTaskProgressController } from '@pages/fileexplorer/controllers/FileExplorerTaskProgressController.ts';
import { FileBrowserViewMode } from '@core/fileexplorerbrowser/viewMode.ts';
import { CollectionRowsReveal } from '@core/collectionpage/rowsReveal.ts';
import { FILE_EXPLORER_VIEW_MODE_STORAGE_KEY } from '@pages/fileexplorer/contracts/contracts.ts';
import { FileExplorerSelectionModel } from '@pages/fileexplorer/state/FileExplorerSelectionState.ts';
import { createFileExplorerUiTaskScheduler } from '@pages/fileexplorer/controllers/fileExplorerUiTaskSchedulerController.ts';
import { createFileExplorerDeeplinkHighlightController } from '@pages/fileexplorer/controllers/page/deeplinkHighlightController.ts';
import { createFileExplorerDeeplinkPreviewController } from '@pages/fileexplorer/controllers/page/deeplinkPreviewController.ts';
import { FileExplorerInitialContentController } from '@pages/fileexplorer/controllers/page/FileExplorerInitialContentController.ts';
import type { FileExplorerPageRuntime, FileExplorerPageRuntimeHost, FileExplorerRuntimeInitializationOptions } from '@pages/fileexplorer/controllers/page/contracts.ts';
import { persistFileExplorerSortState } from '@pages/fileexplorer/controllers/page/fileExplorerPageControlsController.ts';
import { FileExplorerPageSearchController } from '@pages/fileexplorer/controllers/page/searchController.ts';
import { createFileExplorerControllerHost } from '@pages/fileexplorer/controllers/page/service.ts';
import { requireFileExplorerUi } from '@pages/fileexplorer/dom.ts';
import type { FileExplorerSelectionProvider } from '@pages/fileexplorer/types.ts';

const EDITED_IMAGE_TRANSFER_IDLE_MS = minutesToMs(1);

const createFileExplorerPageRuntime = (host: FileExplorerPageRuntimeHost, initialization: FileExplorerRuntimeInitializationOptions): FileExplorerPageRuntime => {
    const ui = requireFileExplorerUi({
        requireHTMLElement: (selector) => host.pageDom.requireHTMLElement(selector),
        optionalHTMLElement: (selector, context) => host.pageDom.optionalHTMLElement(selector, context)
    });
    let disposed = false;
    let listingEventsCleanup: (() => void) | null = null;
    const uiTaskScheduler = createFileExplorerUiTaskScheduler({
        runWithBoundary: (operationId, task) => host.pageLifecycle.run(operationId, task),
        logWarning: (message, error) => {
            errorHandler.warn('FileExplorer', message, error);
        }
    });
    const deeplinkHighlight = createFileExplorerDeeplinkHighlightController({ rowsBody: ui.rowsBody, highlightPath: initialization.highlightPath });
    const fileExplorerApi = host.api.fileExplorer;
    if (!isFileExplorerApi(fileExplorerApi)) {
        throw new Error('File Explorer page requires file explorer API methods');
    }
    const dataHost = createFileExplorerControllerHost(fileExplorerApi, {
        owner: host.owner,
        awaitTask: host.waitForTask,
        showNotification: (message, type) => host.feedback.show(message, type),
        handleError: (error, context, options = {}) => host.feedback.handle(error, context, { notify: options.notify === true }),
        getIconSync: (name, options) => host.services.getIconSync(name, options)
    });
    const commandsController = new FileExplorerCommandsController({
        ui,
        onSelectionModeChanged: (inSelectionMode) => {
            ui.selectionStatusBadge.classList.toggle('u-hidden', !inSelectionMode);
            ui.root.classList.toggle('is-selection-mode', inSelectionMode);
            host.layout.updatePageActions();
        }
    });
    const taskProgressController = new FileExplorerTaskProgressController({
        ui,
        onCancelTask: async (taskId: string): Promise<void> => {
            await host.api.system.cancelTask(taskId, getWebUiUserCancellationReason());
        }
    });
    taskProgressController.initialize();
    const rowsRevealController = new CollectionRowsReveal(ui.root, 'tr[data-file-browser-entry]');
    const recentUploadController = new FileExplorerRecentUploadController();
    let selectionRenderer: (() => void) | null = null;
    const selectionModel = new FileExplorerSelectionModel({ onChange: () => selectionRenderer?.() });

    let invalidatePreparedImages: (() => void) | null = null;
    let navigationHistoryController: FileBrowserNavigationHistory<string> | null = null;
    const dataController = new FileExplorerDataController({
        host: dataHost,
        ui,
        initialSort: initialization.sortState,
        persistSort: (state) => persistFileExplorerSortState(host.storage, state),
        recentUploads: recentUploadController,
        selection: selectionModel,
        rowsReveal: rowsRevealController,
        onStateChanged: (currentPath, isLoading, directoryAvailable) => {
            commandsController.setDirectoryAvailable(directoryAvailable);
            invalidatePreparedImages?.();
            navigationHistoryController?.handleBrowserState(toVirtualPath(currentPath), isLoading);
            deeplinkHighlight.apply();
        },
        onRowsCommitted: () => deeplinkHighlight.apply()
    });
    const controllerHost = { ...dataHost, isDirectoryAvailable: () => dataController.isDirectoryAvailable() };
    const eventHub = getEventHub();
    const releaseListingOnPageHide = (event: Event): void => {
        if (!isPersistedPageHideEvent(event))
            void dataController.releaseListing().catch((error) => {
                const failure = ensureError(error);
                if (claimErrorReporting(failure)) errorHandler.warn('FileExplorer', 'Listing release remains unconfirmed after page termination', failure);
            });
    };
    eventHub.addEventListener('pagehide', releaseListingOnPageHide, { passive: true });
    const viewModeController = new FileBrowserViewMode({
        root: ui.root,
        button: ui.viewModeToggleButton,
        sortSelect: ui.sortSelect,
        sortShell: ui.sortShell,
        storageKey: FILE_EXPLORER_VIEW_MODE_STORAGE_KEY,
        getIconSync: (name, options) => host.services.getIconSync(name, options),
        labels: {
            list: i18n.t('fileExplorer.actions.listView'),
            icons: i18n.t('fileExplorer.actions.iconView')
        },
        prepareCollectionViewModeChange: () => dataController.prepareForViewModeChange(),
        reapplyCollection: () => dataController.reapplyAfterViewModeChange(),
        onActionsChanged: () => host.layout.updatePageActions()
    });
    selectionRenderer = (): void => {
        dataController.syncSelectionRows();
        commandsController.applySelectionView(selectionModel.view());
    };
    const searchController = new FileExplorerPageSearchController({
        requireHTMLElement: (selector) => host.pageDom.requireHTMLElement(selector),
        createStandardSearch: (container, options) => host.layout.createSearch(container, options),
        runUiTask: (operation, task) => uiTaskScheduler.runAsync(operation, task),
        search: (query, signal) => dataController.search(query, signal),
        clearSearch: () => dataController.clearSearch(),
        isDisposed: () => disposed
    });
    const resetSearchOnNavigation = (): void => {
        deeplinkPreview.clear();
        deeplinkHighlight.clear();
        searchController.resetOnNavigation();
    };
    navigationHistoryController = new FileBrowserNavigationHistory<string>({
        host: {
            navigate: async (path) => {
                await dataController.navigate(path);
            },
            resetSearchOnNavigation
        },
        buttons: {
            home: ui.navigateHomeButton,
            previous: ui.navigatePreviousButton,
            next: ui.navigateNextButton,
            up: ui.navigateUpButton
        },
        initialLocation: '/',
        home: '/',
        equals: (first, second) => first === second,
        parentOf: (path) => (path === '/' ? null : parentVirtualPath(path))
    });
    const navigationHistory = navigationHistoryController;

    const selection: FileExplorerSelectionProvider = {
        getCurrentPath: () => dataController.getCurrentPath(),
        getSelectedPaths: () => selectionModel.getSelectedPaths(),
        refresh: async (uploadSession) => {
            await dataController.refreshList();
            if (uploadSession) await recentUploadController.revealPending(uploadSession, (path) => dataController.revealPath(path));
        }
    };
    const operationsController = new FileExplorerOperationsController({
        host: controllerHost,
        ui,
        selection,
        selectionModel,
        recentUploads: recentUploadController
    });
    const batchController = new FileExplorerBatchController({
        host: controllerHost,
        selection,
        selectionModel,
        waitForBatchTask: host.waitForBatchTask
    });
    const contentPreviewModalController = new FileExplorerContentPreviewModalController({
        owner: host.owner,
        requireHTMLElement: (selector, context) => host.pageDom.requireHTMLElement(selector, context),
        modalPresenter: host.modalPresenter,
        showNotification: controllerHost.showNotification,
        handleError: controllerHost.handleError,
        readPath: (path, signal, encoding) => dataController.readPath(path, signal, encoding),
        loadMetadata: (path, signal) => dataController.loadMetadata(path, signal),
        downloadResponse: async (path, signal) => controllerHost.api.download(toVirtualPath(path), buildSignalRequestOptions({ signal })),
        downloadPath: (path) => operationsController.downloadPath(path),
        uploadImage: (file, directory, signal) => controllerHost.api.upload(file, directory, { signal, idleTimeoutMs: EDITED_IMAGE_TRANSFER_IDLE_MS }),
        downloadEditedImage: (path, signal) => controllerHost.api.download(path, { signal, idleTimeoutMs: EDITED_IMAGE_TRANSFER_IDLE_MS }),
        refreshImageListing: () => dataController.refreshList(),
        writeFile: (path, content, digest) => operationsController.writeFile(path, content, digest),
        createFile: (path, content) => operationsController.createFile(path, content),
        movePath: (sourcePath, destinationPath, digest) => operationsController.movePath(sourcePath, destinationPath, digest),
        getCurrentFolderImagePaths: () => dataController.getCurrentFolderImagePaths(),
        runWithBoundary: (operation, task) => host.pageLifecycle.run(operation, task)
    });
    invalidatePreparedImages = () => contentPreviewModalController.invalidatePreparedImages();
    const interactionController = new FileExplorerPageInteractionController({
        host: {
            owner: host.owner,
            showNotification: controllerHost.showNotification,
            handleError: controllerHost.handleError,
            requireHTMLElement: (selector, context) => host.pageDom.requireHTMLElement(selector, context),
            modalPresenter: host.modalPresenter,
            runUiTask: (operation, task) => uiTaskScheduler.runAsync(operation, task)
        },
        data: dataController,
        selection: selectionModel,
        operations: operationsController,
        batch: batchController,
        commands: commandsController,
        taskProgress: taskProgressController,
        contentPreviewModal: contentPreviewModalController,
        viewMode: viewModeController,
        navigationHistory
    });

    const initialSearch = normalizeSearchDisplayQuery(initialization.searchQuery);
    const deeplinkPreview = createFileExplorerDeeplinkPreviewController({ previewPath: initialization.previewPath, isDisposed: () => disposed, openPreview: (path) => contentPreviewModalController.show(path) });
    const initialContentController = new FileExplorerInitialContentController({
        initialPath: initialization.initialPath,
        highlightPath: initialization.highlightPath,
        initialSearch,
        isDisposed: () => disposed,
        runTask: (task) => host.pageLifecycle.run('fileExplorer:initialLoad', task),
        initialize: async (path, signal) => {
            const runtime = await host.streaming.ensureRuntime();
            if (disposed || signal?.aborted) return;
            if (!listingEventsCleanup) listingEventsCleanup = subscribeFileExplorerListingEvents({ connection: runtime.connection, signal: host.pageLifecycle.signal(), isCurrent: () => !disposed && host.services.mountScope.admission.isCurrent(), invalidate: () => dataController.invalidateListing(), recover: () => dataController.refreshList() });
            await dataController.initialize(path, signal ?? undefined);
        },
        revealPath: (path) => dataController.revealPath(path),
        applyInitialSearch: (query, signal) => searchController.applyInitialSearch(query, signal),
        openPreview: () => deeplinkPreview.open()
    });
    const navigateHome = async (): Promise<void> => {
        if (disposed) {
            return;
        }
        await uiTaskScheduler.runAsync('fileExplorer:navigate:home', async () => {
            if (disposed) {
                return;
            }
            await navigationHistory.navigateHome();
        });
    };
    const navigatePrevious = async (): Promise<void> => {
        await uiTaskScheduler.runAsync('fileExplorer:navigate:previous', async () => {
            if (disposed) {
                return;
            }
            await navigationHistory.navigatePrevious();
        });
    };
    const navigateNext = async (): Promise<void> => {
        await uiTaskScheduler.runAsync('fileExplorer:navigate:next', async () => {
            if (disposed) {
                return;
            }
            await navigationHistory.navigateNext();
        });
    };
    const navigateUp = async (): Promise<void> => {
        await uiTaskScheduler.runAsync('fileExplorer:navigate:up', async () => {
            if (disposed) {
                return;
            }
            await navigationHistory.navigateUp();
        });
    };
    const navigatePath = async (path: string): Promise<void> => {
        await uiTaskScheduler.runAsync('fileExplorer:navigate:path', async () => {
            if (disposed) {
                return;
            }
            await navigationHistory.navigate(toVirtualPath(path));
        });
    };
    const applyCurrentSortSelection = async (): Promise<void> => {
        const requestedColumn = consumeRepeatableDropdownSelection(ui.sortSelect);
        await uiTaskScheduler.runAsync('fileExplorer:change:fileExplorer.sort', async () => {
            if (disposed) {
                return;
            }
            await dataController.sort(requestedColumn);
        });
    };
    const loadNextPage = async (): Promise<void> => {
        await uiTaskScheduler.runAsync('fileExplorer:listing:next', async () => {
            if (disposed) return;
            await dataController.loadNextPage();
        });
    };

    return {
        ui,
        dataController,
        operationsController,
        interactionController,
        prepareInitialContent: (signal) => initialContentController.prepare(signal),
        holdInitialReveal: () => rowsRevealController.holdRelease(),
        releaseInitialReveal: () => {
            rowsRevealController.releaseNow();
            rowsRevealController.resumeAutoRelease();
            if (initialSearch || initialization.highlightPath || initialization.previewPath) host.pageLifecycle.runDetached('fileExplorer:initialTarget', (signal) => initialContentController.reveal(signal));
        },
        navigateHome,
        navigatePrevious,
        navigateNext,
        navigateUp,
        navigatePath,
        applyCurrentSortSelection,
        loadNextPage,
        setModalOpen: (modalOpen: boolean) => commandsController.setModalOpen(modalOpen),
        resetSearchOnNavigation,
        clearDeeplinkHighlight: deeplinkHighlight.clear,
        destroy: async () => {
            disposed = true;
            const failures: Error[] = [];
            for (const dispose of [() => listingEventsCleanup?.(), () => eventHub.removeEventListener('pagehide', releaseListingOnPageHide), () => uiTaskScheduler.dispose(), () => interactionController.destroy(), () => navigationHistory.destroy(), () => batchController.destroy(), () => operationsController.destroy(), () => recentUploadController.clear(), () => deeplinkHighlight.clear(), () => deeplinkPreview.clear(), () => contentPreviewModalController.dispose(), () => taskProgressController.destroy(), () => commandsController.destroy(), () => rowsRevealController.dispose(), () => dataController.destroy()])
                await runAsyncCleanupStepCollectingFailure(async () => {
                    await dispose();
                }, failures);
            throwCollectedCleanupFailures(failures);
        }
    };
};

export { createFileExplorerPageRuntime };
export type { FileExplorerPageRuntime, FileExplorerPageRuntimeHost };
