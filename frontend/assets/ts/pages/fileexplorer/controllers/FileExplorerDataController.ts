/* SoAI - File explorer page control layer data controller [frontend/assets/ts/pages/fileexplorer/controllers/FileExplorerDataController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { subscribeFileExplorerReleaseRecovery } from '@pages/fileexplorer/realtime/events.ts';
import { buildSignalRequestOptions } from '@core/api/requestOptions.ts';
import { FILE_EXPLORER_SORT_COLUMN_DEFAULT_DIRECTIONS, FILE_EXPLORER_SORT_COLUMNS, sortFileExplorerEntries, type FileExplorerSortColumn } from '@core/fileexplorerbrowser/entrySorting.ts';
import { DirectoryListingController } from '@core/fileexplorerbrowser/directoryListingController.ts';
import { FileBrowserBreadcrumbWidget } from '@core/fileexplorerbrowser/breadcrumbWidget.ts';
import { syncRowSelectionControls } from '@core/fileexplorerbrowser/rowMarkup.ts';
import { FileBrowserRowsRenderer } from '@core/fileexplorerbrowser/rowsRenderer.ts';
import type { CollectionRowsReveal } from '@core/collectionpage/rowsReveal.ts';
import { syncFileBrowserSortIndicators } from '@core/fileexplorerbrowser/sortControl.ts';
import { renderFileBrowserListingStatus } from '@core/fileexplorerbrowser/tableMarkup.ts';
import { isFileBrowserImagePreviewMimeType } from '@core/fileexplorerbrowser/mediaClassification.ts';
import type { FileBrowserReadPayload, DirectoryListingBrowserState, FileBrowserEntry, FileBrowserMetadata } from '@core/fileexplorerbrowser/types.ts';
import { parseFileBrowserMetadataPayload, parseFileBrowserReadPayload } from '@core/fileexplorerbrowser/payloads.ts';
import { basenameVirtualPath, parentVirtualPath, resolveAbsolutePath, resolveFileBrowserEnteredPath, toVirtualPath } from '@core/fileexplorerbrowser/paths.ts';
import { i18n } from '@core/i18n/index.ts';
import { requireSortableColumn, resolveNextSortState, type SortDirection } from '@core/ui/tables/sortableTable.ts';
import { syncSortControl } from '@core/uiprimitives/sortableList.ts';
import { FILE_EXPLORER_ACTION_CLEAR_HIGHLIGHT, FILE_EXPLORER_ACTION_NAVIGATE_PATH, FILE_EXPLORER_ACTION_PATH_EDIT_START, FILE_EXPLORER_ACTION_ROW_OPEN, FILE_EXPLORER_ACTION_SELECT_ROW } from '@features/fileexplorer/public.ts';
import { notifyFileExplorerListingFailure, resolveFileExplorerBrowserErrorMessage } from '@pages/fileexplorer/controllers/fileExplorerHttpErrorController.ts';
import type { FileExplorerRecentUploadController } from '@pages/fileexplorer/controllers/FileExplorerRecentUploadController.ts';
import { FileExplorerUploadRevealController } from '@pages/fileexplorer/controllers/FileExplorerUploadRevealController.ts';
import { createFileExplorerSortControlDefinition, type FileExplorerSortState } from '@pages/fileexplorer/controllers/page/fileExplorerPageControlsController.ts';
import type { FileExplorerSelectionModel } from '@pages/fileexplorer/state/FileExplorerSelectionState.ts';
import type { FileExplorerControllerHost, FileExplorerUiRefs } from '@pages/fileexplorer/types.ts';
import { runAsyncCleanupStepCollectingFailure, runCleanupStepCollectingFailure, throwCollectedCleanupFailures } from '@core/lifecycle/cleanup.ts';

class FileExplorerDataController {
    readonly #host: Omit<FileExplorerControllerHost, 'isDirectoryAvailable'>;
    readonly #ui: FileExplorerUiRefs;
    readonly #onStateChanged: (currentPath: string, isLoading: boolean, directoryAvailable: boolean) => void;
    readonly #browser: DirectoryListingController;
    readonly #recentUploads: FileExplorerRecentUploadController;
    readonly #selection: FileExplorerSelectionModel;
    readonly #persistSort: (state: FileExplorerSortState) => void;
    readonly #uploadReveal: FileExplorerUploadRevealController;
    readonly #rowsRenderer: FileBrowserRowsRenderer;
    readonly #breadcrumb: FileBrowserBreadcrumbWidget;
    #currentPath = '/';
    #displayPath = '/';
    #workspacePathResolved: string | null = null;
    #entries: FileBrowserEntry[] = [];
    #sortColumn: FileExplorerSortColumn = 'name';
    #sortDirection: SortDirection = 'asc';
    #isLoading = false;
    #isLoadingMore = false;
    #errorMessage: string | null = null;
    #query = '';
    #preservedScrollTop: number | null = null;
    #resetRowsScroll = false;
    #retainRowsDuringReload = false;

    constructor(dependencies: { host: Omit<FileExplorerControllerHost, 'isDirectoryAvailable'>; ui: FileExplorerUiRefs; initialSort: FileExplorerSortState; persistSort: (state: FileExplorerSortState) => void; recentUploads: FileExplorerRecentUploadController; selection: FileExplorerSelectionModel; rowsReveal: CollectionRowsReveal; onStateChanged: (currentPath: string, isLoading: boolean, directoryAvailable: boolean) => void; onRowsCommitted?: (() => void) | undefined }) {
        this.#host = dependencies.host;
        this.#ui = dependencies.ui;
        this.#sortColumn = dependencies.initialSort.column;
        this.#sortDirection = dependencies.initialSort.direction;
        this.#persistSort = dependencies.persistSort;
        this.#recentUploads = dependencies.recentUploads;
        this.#selection = dependencies.selection;
        this.#onStateChanged = dependencies.onStateChanged;
        this.#uploadReveal = new FileExplorerUploadRevealController({
            rowsBody: dependencies.ui.rowsBody,
            recentUploads: dependencies.recentUploads
        });
        this.#browser = new DirectoryListingController({
            subscribeReleaseRecovery: subscribeFileExplorerReleaseRecovery,
            api: dependencies.host.api,
            awaitTask: dependencies.host.awaitTask,
            errorResolver: { resolve: (error) => resolveFileExplorerBrowserErrorMessage(error) },
            initialSort: { column: this.#sortColumn, direction: this.#sortDirection },
            captureSelection: () => {
                const captured = this.#selection.captureSelection(this.#selection.getSelectedPaths());
                return { paths: [...captured.selectedPaths.keys()], removeMissing: (paths) => this.#selection.removeDeletedPaths(captured, paths) };
            },
            onError: (error) => this.#handleError(error, 'File Explorer data operation failed'),
            onStateChange: (state) => this.#applyBrowserState(state)
        });
        this.#rowsRenderer = new FileBrowserRowsRenderer({
            rowsBody: dependencies.ui.rowsBody,
            actions: { rowOpen: FILE_EXPLORER_ACTION_ROW_OPEN, selectRow: FILE_EXPLORER_ACTION_SELECT_ROW, clearHighlight: FILE_EXPLORER_ACTION_CLEAR_HIGHLIGHT },
            labels: { parent: i18n.t('fileExplorer.actions.parent'), empty: i18n.t('fileExplorer.status.empty'), loading: i18n.t('fileExplorer.status.loading') },
            getIconSync: dependencies.host.getIconSync,
            isRecentEntry: (entry) => dependencies.recentUploads.isEntryRecent(entry),
            revealRows: (rows) => dependencies.rowsReveal.reveal(this.#ui.rowsBody, rows),
            armCommittedRows: (rows) => dependencies.rowsReveal.armCommittedRows(rows),
            onCommit: () => this.#handleRowsCommit(dependencies.onRowsCommitted),
            onError: (error) => this.#handleError(error, 'File Explorer row rendering failed')
        });
        this.#breadcrumb = new FileBrowserBreadcrumbWidget({ container: dependencies.ui.breadcrumb, actions: { navigatePath: FILE_EXPLORER_ACTION_NAVIGATE_PATH, pathEditStart: FILE_EXPLORER_ACTION_PATH_EDIT_START }, editPathLabel: i18n.t('fileExplorer.actions.editPath'), getIconSync: (name, options) => dependencies.host.getIconSync(name, options) });
        this.#syncSortSelect();
    }

    async destroy(): Promise<void> {
        const failures: Error[] = [];
        const release = this.releaseListing();
        runCleanupStepCollectingFailure(() => this.#rowsRenderer.dispose(), failures);
        runCleanupStepCollectingFailure(() => this.#breadcrumb.dispose(), failures);
        await runAsyncCleanupStepCollectingFailure(() => release, failures);
        throwCollectedCleanupFailures(failures);
    }

    releaseListing(): Promise<void> {
        return this.#browser.destroy();
    }

    isDirectoryAvailable(): boolean {
        return this.#browser.getState().freshness !== 'unavailable';
    }

    getCurrentPath(): string {
        return this.#currentPath;
    }

    getDisplayPath(): string {
        return this.#displayPath;
    }

    hasListedEntry(path: string | undefined): boolean {
        return this.#entries.some((entry) => entry.path === path);
    }

    resolveEnteredPath(value: string): string | null {
        return resolveFileBrowserEnteredPath(this.#workspacePathResolved, value);
    }

    getCurrentFolderImagePaths(): readonly string[] {
        return sortFileExplorerEntries(this.#entries, this.#sortColumn, this.#sortDirection)
            .filter((entry) => {
                return !entry.isDirectory && parentVirtualPath(entry.path) === this.#currentPath && isFileBrowserImagePreviewMimeType(entry.mimeType);
            })
            .map((entry) => entry.path);
    }

    async initialize(path: string = '/', signal?: AbortSignal): Promise<void> {
        await this.#browser.initialize(path, signal);
    }

    refreshList(): Promise<boolean> {
        return this.#browser.refresh();
    }

    invalidateListing(): Promise<boolean> {
        return this.#browser.invalidate();
    }

    async navigate(path: string): Promise<void> {
        await this.#browser.navigate(path);
    }

    async search(query: string, signal?: AbortSignal): Promise<boolean> {
        return await this.#browser.search(query, signal ? { signal } : {});
    }

    async clearSearch(): Promise<void> {
        await this.#browser.clearSearch();
    }

    async loadNextPage(): Promise<void> {
        if (!(await this.#rowsRenderer.waitForLoadedEnd())) return;
        await this.#browser.loadNextPage();
    }

    prepareForViewModeChange(): void {
        this.#rowsRenderer.prepareForViewModeChange();
    }

    reapplyAfterViewModeChange(): void {
        this.#renderRows(false);
    }

    async revealPath(path: string): Promise<boolean> {
        const normalizedPath = toVirtualPath(path);
        if (parentVirtualPath(normalizedPath) !== this.#currentPath) return false;
        const found = await this.#browser.loadPageContaining(basenameVirtualPath(normalizedPath));
        return found && (await this.#rowsRenderer.revealPath(normalizedPath));
    }

    async loadMetadata(path: string, signal?: AbortSignal): Promise<FileBrowserMetadata> {
        return parseFileBrowserMetadataPayload(await this.#host.api.metadata(toVirtualPath(path), buildSignalRequestOptions({ signal })));
    }

    async readPath(path: string, signal?: AbortSignal, encoding?: 'windows-1252'): Promise<FileBrowserReadPayload> {
        return parseFileBrowserReadPayload(await this.#host.api.readPreview(toVirtualPath(path), { ...buildSignalRequestOptions({ signal }), ...(encoding ? { encoding } : {}) }), path);
    }

    syncSelectionRows(): void {
        const selectedPaths = new Set(this.#selection.getSelectedPaths());
        syncRowSelectionControls(this.#ui.rowsBody, selectedPaths, FILE_EXPLORER_ACTION_SELECT_ROW);
        const selectionCount = selectedPaths.size;
        const entryCount = this.#entries.length;
        const selectedEntryCount = this.#entries.filter((entry) => selectedPaths.has(entry.path)).length;
        this.#ui.selectionCount.textContent = String(selectionCount);
        this.#ui.selectAllToggle.checked = entryCount > 0 && selectedEntryCount === entryCount;
        this.#ui.selectAllToggle.indeterminate = selectedEntryCount > 0 && selectedEntryCount < entryCount;
    }

    async sort(column: string): Promise<void> {
        const sortColumn = requireSortableColumn(FILE_EXPLORER_SORT_COLUMNS, column, 'file explorer');
        const nextSort = resolveNextSortState({ column: this.#sortColumn, direction: this.#sortDirection }, sortColumn, FILE_EXPLORER_SORT_COLUMN_DEFAULT_DIRECTIONS[sortColumn]);
        this.#sortColumn = nextSort.column;
        this.#sortDirection = nextSort.direction;
        this.#persistSortState();
        await this.#renderAfterSortChange();
    }

    #persistSortState(): void {
        this.#persistSort({ column: this.#sortColumn, direction: this.#sortDirection });
    }

    async #renderAfterSortChange(): Promise<void> {
        if (!this.#query) {
            await this.#browser.setSort(this.#sortColumn, this.#sortDirection);
            return;
        }
        if (this.#isLoading) {
            this.#renderRows(false);
            return;
        }
        this.#renderRows(true);
        this.#emitStateChanged();
    }

    #applyBrowserState(state: DirectoryListingBrowserState): void {
        renderFileBrowserListingStatus(this.#ui, state);
        if (state.isLoading) {
            const samePath = toVirtualPath(state.currentPath) === toVirtualPath(this.#currentPath);
            this.#preservedScrollTop = samePath ? this.#ui.rowsBody.scrollTop : null;
            if (!samePath || state.query !== this.#query) this.#retainRowsDuringReload = false;
            else if (!this.#isLoading && this.#entries.length > 0) this.#retainRowsDuringReload = true;
            this.#resetRowsScroll = !samePath;
            this.#recentUploads.handleListingLoad(state.currentPath, state.sessionRevision);
        } else this.#recentUploads.handleListingLoad(state.currentPath, state.sessionRevision, 'reconciliation');
        this.#currentPath = state.currentPath;
        this.#workspacePathResolved = state.workspacePathResolved;
        this.#query = state.query;
        this.#isLoading = state.isLoading;
        this.#isLoadingMore = state.isLoadingMore;
        this.#errorMessage = state.errorMessage;
        this.#entries = state.isLoading ? [] : [...state.entries];
        if (state.isLoading) {
            if (!this.#retainRowsDuringReload) this.#renderRows(false);
            this.#renderBreadcrumb(state.currentPath);
            this.#updateSortIndicators();
            this.#selection.beginLoading(state.currentPath);
            this.#emitStateChanged();
            return;
        }
        const animateLayout = this.#retainRowsDuringReload;
        this.#retainRowsDuringReload = false;
        this.#renderRows(animateLayout);
        this.#renderBreadcrumb(state.currentPath);
        this.#selection.syncEntries(
            state.currentPath,
            this.#entries.map((entry) => entry.path)
        );
        this.#emitStateChanged();
    }

    #renderBreadcrumb(currentPath: string): void {
        this.#displayPath = resolveAbsolutePath(this.#workspacePathResolved, currentPath) ?? currentPath;
        this.#breadcrumb.render({
            virtualPath: currentPath,
            displayPath: this.#displayPath,
            workspaceRootLabel: resolveAbsolutePath(this.#workspacePathResolved, '/') ?? '/'
        });
    }

    #renderRows(animateLayout: boolean): void {
        const sorted = this.#query ? sortFileExplorerEntries(this.#entries, this.#sortColumn, this.#sortDirection) : this.#entries;
        this.#rowsRenderer.update({
            entries: this.#isLoading ? [] : sorted,
            currentPath: this.#currentPath,
            isLoading: this.#isLoading,
            isSearching: this.#query !== '',
            sessionRevision: this.#browser.getState().sessionRevision,
            isLoadingMore: this.#isLoadingMore,
            loadingLabel: this.#loadingLabel(),
            resetScroll: this.#resetRowsScroll,
            animateLayout,
            errorMessage: this.#errorMessage
        });
        this.#updateSortIndicators();
    }

    #loadingLabel(): string {
        return this.#query ? i18n.t('fileExplorer.status.searching') : i18n.t('fileExplorer.status.loading');
    }

    #handleRowsCommit(onRowsCommitted: (() => void) | undefined): void {
        if (!this.#isLoading && this.#preservedScrollTop !== null) {
            this.#ui.rowsBody.scrollTop = this.#preservedScrollTop;
            this.#preservedScrollTop = null;
        }
        if (!this.#isLoading) this.#resetRowsScroll = false;
        const mountedPaths = new Set(
            Array.from(this.#ui.rowsBody.rows)
                .map((row) => row.dataset['path'])
                .filter((path): path is string => path !== undefined)
        );
        this.#uploadReveal.reveal(this.#entries.filter((entry) => mountedPaths.has(entry.path)));
        this.syncSelectionRows();
        onRowsCommitted?.();
    }

    #updateSortIndicators(): void {
        const table = this.#ui.rowsBody.closest('table');
        if (!table) {
            throw new Error('File Explorer table is missing required sortable header scope');
        }
        const state = { column: this.#sortColumn, direction: this.#sortDirection };
        syncFileBrowserSortIndicators({ table, contextLabel: 'File Explorer', sortSelect: this.#ui.sortSelect, state, definition: createFileExplorerSortControlDefinition(state), getIconSync: this.#host.getIconSync });
    }

    #syncSortSelect(): void {
        syncSortControl(this.#ui.sortSelect, createFileExplorerSortControlDefinition({ column: this.#sortColumn, direction: this.#sortDirection }));
    }

    #emitStateChanged(): void {
        this.#onStateChanged(this.#currentPath, this.#isLoading, this.isDirectoryAvailable());
    }

    #handleError(error: Error, context: string): void {
        if (notifyFileExplorerListingFailure(this.#host, error)) {
            return;
        }
        this.#host.handleError(error, context, { notify: true });
    }
}

export { FileExplorerDataController };
