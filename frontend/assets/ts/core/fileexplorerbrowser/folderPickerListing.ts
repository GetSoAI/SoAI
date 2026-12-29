/* SoAI - Shared folder picker listing presentation [frontend/assets/ts/core/fileexplorerbrowser/folderPickerListing.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { FileBrowserBreadcrumbWidget } from '@core/fileexplorerbrowser/breadcrumbWidget.ts';
import { FOLDER_PICKER_ACTION_NAVIGATE_PATH, FOLDER_PICKER_ACTION_PATH_EDIT_START, FOLDER_PICKER_ACTION_ROW_OPEN } from '@core/fileexplorerbrowser/folderPickerModalContracts.ts';
import type { FolderPickerModalElements } from '@core/fileexplorerbrowser/folderPickerModalDom.ts';
import { createFolderPickerSortControlDefinition } from '@core/fileexplorerbrowser/folderPickerView.ts';
import { isSameFilesystemLocation, parentVirtualPath, resolveAbsolutePath } from '@core/fileexplorerbrowser/paths.ts';
import { FileBrowserRowsRenderer } from '@core/fileexplorerbrowser/rowsRenderer.ts';
import { CollectionRowsReveal } from '@core/collectionpage/rowsReveal.ts';
import { syncFileBrowserSortIndicators } from '@core/fileexplorerbrowser/sortControl.ts';
import type { FileExplorerSortColumn } from '@core/fileexplorerbrowser/entrySorting.ts';
import { renderFileBrowserListingStatus } from '@core/fileexplorerbrowser/tableMarkup.ts';
import type { DirectoryBrowserState } from '@core/fileexplorerbrowser/types.ts';
import { i18n } from '@core/i18n/index.ts';
import { runCleanupStepCollectingFailure, throwCollectedCleanupFailures } from '@core/lifecycle/cleanup.ts';
import { getIconSync } from '@core/ui/icons/iconservice/public.ts';
import { setSearchFieldLoading } from '@core/ui/searchField.ts';
import type { SortState } from '@core/ui/tables/sortableTable.ts';

class FolderPickerListingView {
    readonly #modalId: string;
    readonly #elements: FolderPickerModalElements;
    readonly #rows: FileBrowserRowsRenderer;
    readonly #reveal: CollectionRowsReveal;
    readonly #breadcrumb: FileBrowserBreadcrumbWidget;
    #renderedRoots: readonly string[] = [];
    #renderedLocationRevision = -1;
    #renderedQuery = '';
    #renderedSort: SortState<FileExplorerSortColumn> | null = null;
    #renderedEntries: DirectoryBrowserState['entries'] | null = null;
    #sortMotionPending = false;
    #selectedPath: string | null = null;

    constructor(options: { modalId: string; elements: FolderPickerModalElements; onError: (error: Error) => void; onRowsCommitted: () => void }) {
        this.#modalId = options.modalId;
        this.#elements = options.elements;
        this.#reveal = new CollectionRowsReveal(options.elements.root, 'tr[data-file-browser-entry]');
        this.#rows = new FileBrowserRowsRenderer({
            rowsBody: options.elements.rowsBody,
            actions: { rowOpen: FOLDER_PICKER_ACTION_ROW_OPEN },
            labels: { parent: i18n.t('fileExplorer.actions.parent'), empty: i18n.t('common.folderPicker.empty'), loading: i18n.t('common.folderPicker.loading') },
            getIconSync,
            isRecentEntry: () => false,
            revealRows: (rows) => this.#reveal.reveal(options.elements.rowsBody, rows),
            armCommittedRows: (rows) => this.#reveal.armCommittedRows(rows),
            onCommit: () => {
                this.#syncSelection();
                options.onRowsCommitted();
            },
            onError: options.onError
        });
        this.#breadcrumb = new FileBrowserBreadcrumbWidget({ container: options.elements.breadcrumb, actions: { navigatePath: FOLDER_PICKER_ACTION_NAVIGATE_PATH, pathEditStart: FOLDER_PICKER_ACTION_PATH_EDIT_START }, editPathLabel: i18n.t('fileExplorer.actions.editPath'), getIconSync });
    }

    render(state: DirectoryBrowserState, sort: SortState<FileExplorerSortColumn>): void {
        this.#renderRows(state, sort);
        this.#renderBreadcrumb(state);
        this.#renderRootSelector(state);
        this.#renderStatus(state);
        this.syncSort(sort);
    }

    syncSort(sort: SortState<FileExplorerSortColumn>): void {
        syncFileBrowserSortIndicators({ table: this.#elements.table, contextLabel: 'Folder picker', sortSelect: this.#elements.sortSelect, state: sort, definition: createFolderPickerSortControlDefinition(this.#modalId, sort, false), getIconSync });
    }

    get selectedPath(): string | null {
        return this.#selectedPath;
    }

    selectPath(path: string | null): void {
        if (this.#selectedPath === path) return;
        this.#selectedPath = path;
        this.#syncSelection();
    }

    prepareForViewModeChange(): void {
        this.#rows.prepareForViewModeChange();
    }

    isLoadedEndRendered(): boolean {
        return this.#rows.isLoadedEndRendered();
    }

    dispose(): void {
        const failures: Error[] = [];
        runCleanupStepCollectingFailure(() => this.#rows.dispose(), failures);
        runCleanupStepCollectingFailure(() => this.#breadcrumb.dispose(), failures);
        runCleanupStepCollectingFailure(() => this.#reveal.dispose(), failures);
        throwCollectedCleanupFailures(failures);
    }

    #renderRows(state: DirectoryBrowserState, sort: SortState<FileExplorerSortColumn>): void {
        const locationChanged = state.locationRevision !== this.#renderedLocationRevision;
        const queryChanged = state.query !== this.#renderedQuery;
        if (locationChanged || queryChanged || (this.#selectedPath !== null && !state.entries.some((entry) => entry.path === this.#selectedPath))) this.selectPath(null);
        const sortChanged = this.#renderedSort !== null && (this.#renderedSort.column !== sort.column || this.#renderedSort.direction !== sort.direction);
        this.#sortMotionPending = !locationChanged && !queryChanged && !state.isLoading && (sortChanged || this.#sortMotionPending);
        const animateLayout = this.#sortMotionPending && state.entries !== this.#renderedEntries;
        if (animateLayout) this.#sortMotionPending = false;
        this.#renderedSort = sort;
        this.#renderedEntries = state.entries;
        this.#renderedLocationRevision = state.locationRevision;
        this.#renderedQuery = state.query;
        this.#rows.update({
            entries: state.entries,
            currentPath: state.currentPath,
            parentPath: state.currentPath === '/' ? null : parentVirtualPath(state.currentPath),
            locationRevision: state.locationRevision,
            isLoading: state.isLoading,
            isSearching: state.activity === 'searching' && state.query !== '',
            sessionRevision: state.sessionRevision,
            isLoadingMore: state.isLoadingMore,
            loadingLabel: state.query ? i18n.t('common.folderPicker.searching') : i18n.t('common.folderPicker.loading'),
            resetScroll: locationChanged || queryChanged,
            animateLayout,
            errorMessage: state.errorMessage
        });
    }

    #syncSelection(): void {
        for (const row of this.#elements.rowsBody.rows) {
            if (row.dataset['parentRow'] === '1' || row.dataset['path'] === undefined) continue;
            if (row.dataset['path'] === this.#selectedPath) row.setAttribute('aria-selected', 'true');
            else row.removeAttribute('aria-selected');
        }
    }

    #renderBreadcrumb(state: DirectoryBrowserState): void {
        const rootPath = state.workspacePathResolved;
        if (rootPath === null) return;
        const displayPath = resolveAbsolutePath(rootPath, state.currentPath) ?? state.currentPath;
        this.#breadcrumb.render({ virtualPath: state.currentPath, displayPath, workspaceRootLabel: rootPath });
    }

    #renderRootSelector(state: DirectoryBrowserState): void {
        const select = this.#elements.rootSelect;
        if (!select) return;
        if (this.#renderedRoots !== state.rootPaths) {
            select.replaceChildren(
                ...state.rootPaths.map((rootPath) => {
                    const option = select.ownerDocument.createElement('option');
                    option.value = rootPath;
                    option.textContent = rootPath;
                    return option;
                })
            );
            this.#renderedRoots = state.rootPaths;
        }
        const activeRoot = state.pendingRootPath ?? state.workspacePathResolved;
        select.value = activeRoot === null ? '' : (state.rootPaths.find((rootPath) => isSameFilesystemLocation(rootPath, activeRoot)) ?? activeRoot);
        select.classList.toggle('u-hidden', state.rootPaths.length <= 1);
    }

    #renderStatus(state: DirectoryBrowserState): void {
        const transitioning = state.activity === 'navigating' || state.activity === 'validating';
        renderFileBrowserListingStatus(this.#elements, { ...state, errorMessage: null, query: transitioning ? '' : state.query, isLoading: state.isLoading || transitioning });
        const searchContainer = this.#elements.searchInput.closest('.searchbar-container');
        if (searchContainer instanceof HTMLElement) setSearchFieldLoading(searchContainer, state.isLoading && state.query.length > 0);
        this.#elements.root.setAttribute('aria-busy', state.activity === 'idle' ? 'false' : 'true');
    }
}

export { FolderPickerListingView };
