/* SoAI - Shared file explorer browser folder picker modal session [frontend/assets/ts/core/fileexplorerbrowser/folderPickerModalSession.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { bindPageActionDispatcher } from '@core/dom/dataActionBinding.ts';
import { dom } from '@core/dom/dom.ts';
import { measureScrollEdges } from '@core/dom/scrollGeometry.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { FILE_EXPLORER_SORT_COLUMN_DEFAULT_DIRECTIONS, FILE_EXPLORER_SORT_COLUMNS, type FileExplorerSortColumn } from '@core/fileexplorerbrowser/entrySorting.ts';
import { createFolderPickerAddressEditor } from '@core/fileexplorerbrowser/folderPickerAddressEditor.ts';
import { FolderPickerListingView } from '@core/fileexplorerbrowser/folderPickerListing.ts';
import { FOLDER_PICKER_ACTION_NAVIGATE_HOME, FOLDER_PICKER_ACTION_NAVIGATE_NEXT, FOLDER_PICKER_ACTION_NAVIGATE_PATH, FOLDER_PICKER_ACTION_NAVIGATE_PREVIOUS, FOLDER_PICKER_ACTION_NAVIGATE_UP, FOLDER_PICKER_ACTION_PATH_EDIT_SAVE, FOLDER_PICKER_ACTION_PATH_EDIT_START, FOLDER_PICKER_ACTION_REFRESH, FOLDER_PICKER_ACTION_ROW_OPEN, FOLDER_PICKER_ACTION_SORT, FOLDER_PICKER_ACTION_TOGGLE_VIEW_MODE, isFolderPickerAction, type FolderPickerModalOptions, type FolderPickerResult } from '@core/fileexplorerbrowser/folderPickerModalContracts.ts';
import { FOLDER_PICKER_MODAL_ID, resolveFolderPickerModalElements, resolveFolderPickerModalScaffoldElements } from '@core/fileexplorerbrowser/folderPickerModalDom.ts';
import { resolveFolderPickerParentLocation, resolveFolderPickerSelection } from '@core/fileexplorerbrowser/folderPickerModalPaths.ts';
import { renderFolderPickerModalMarkup, resolveBrowserErrorMessage } from '@core/fileexplorerbrowser/folderPickerView.ts';
import { FileBrowserNavigationHistory } from '@core/fileexplorerbrowser/navigationHistory.ts';
import { isSameFilesystemLocation, resolveAbsolutePath } from '@core/fileexplorerbrowser/paths.ts';
import { bindFileBrowserRowSelection } from '@core/fileexplorerbrowser/rowSelectionGesture.ts';
import { DirectoryBrowserController } from '@core/fileexplorerbrowser/service.ts';
import { FileBrowserViewMode, resolveFileBrowserInitialViewMode } from '@core/fileexplorerbrowser/viewMode.ts';
import { isAbsoluteFilesystemPath } from '@core/filePathResolution.ts';
import { i18n } from '@core/i18n/index.ts';
import { measureLayoutViewport } from '@core/layout/elementGeometry.ts';
import { runAsyncCleanupStepCollectingFailure, runCleanupStepCollectingFailure, throwCollectedCleanupFailures } from '@core/lifecycle/cleanup.ts';
import type { ModalPresenterApi } from '@core/modals/modalPresenter.ts';
import { runModalSession } from '@core/modals/modalSession.ts';
import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import { EMPTY_UI_HTML } from '@core/security/uiHtml.ts';
import { consumeRepeatableDropdownSelection } from '@core/ui/dropdown/selectControl.ts';
import { getIconSync } from '@core/ui/icons/iconservice/public.ts';
import { requireSortableColumn, resolveNextSortState, type SortState } from '@core/ui/tables/sortableTable.ts';

const FOLDER_PICKER_VIEW_MODE_STORAGE_KEY = 'soai.folderPicker.viewMode';

const runFolderPickerModalSession = async (dependencies: { presenter: ModalPresenterApi; options: FolderPickerModalOptions }): Promise<FolderPickerResult | null> => {
    const { presenter, options } = dependencies;
    const modalId = FOLDER_PICKER_MODAL_ID;
    return await runModalSession<FolderPickerResult | null>({
        owner: options.owner,
        presenter,
        modalId,
        signal: options.signal,
        onAlreadyOpen: 'replace',
        initialResult: null,
        initialize: ({ modal, signal, setResult, close }) => {
            const { titleElement, bodySlot, footerSlot } = resolveFolderPickerModalScaffoldElements(modal);
            const clearSlots = (): void => {
                dom.setHTML(bodySlot, EMPTY_UI_HTML, { escape: false });
                dom.setHTML(footerSlot, EMPTY_UI_HTML, { escape: false });
            };
            titleElement.textContent = options.title;
            modal.setAttribute('aria-label', options.title);
            const browseOnly = options.browseOnly === true;
            const viewMode = resolveFileBrowserInitialViewMode(FOLDER_PICKER_VIEW_MODE_STORAGE_KEY, measureLayoutViewport().width);
            const initialSort: SortState<FileExplorerSortColumn> = { column: 'name', direction: 'asc' };
            const markup = renderFolderPickerModalMarkup({ modalId, message: options.message, hostMode: options.source.type === 'host', browseOnly, resetLabel: options.resetLabel ?? null, viewMode, sortState: initialSort });
            dom.setHTML(bodySlot, markup.body, { escape: false });
            dom.setHTML(footerSlot, markup.footer, { escape: false });
            const cleanups: Array<() => void> = [clearSlots];
            try {
                const elements = resolveFolderPickerModalElements(modal);
                let active = true;
                let confirming = false;
                let addressFeedback: string | null = null;
                let navigationSucceeded = false;
                let historyRootPath: string | null = null;
                let ready = false;
                const listing = new FolderPickerListingView({
                    modalId,
                    elements,
                    onError: (error) => errorHandler.warn('FolderPicker', 'Folder row rendering failed', error),
                    onRowsCommitted: () => undefined
                });
                cleanups.push(() => listing.dispose());
                const committedLocation = (): string => {
                    const state = browser.getState();
                    return resolveAbsolutePath(state.workspacePathResolved, state.currentPath) ?? '';
                };
                const syncControls = (): void => {
                    if (!active || !ready) return;
                    const state = browser.getState();
                    const locked = !state.initialized || confirming;
                    history.setBusy(state.activity !== 'idle' || confirming || editor.isPending);
                    elements.searchInput.readOnly = locked;
                    elements.searchInput.setAttribute('aria-disabled', locked ? 'true' : 'false');
                    elements.refreshButton.disabled = confirming || editor.isPending || state.activity === 'initializing';
                    elements.sortSelect.disabled = locked;
                    elements.viewModeButton.disabled = confirming;
                    if (elements.rootSelect) elements.rootSelect.disabled = locked || editor.isPending;
                    if (elements.resetButton) elements.resetButton.disabled = confirming;
                    if (elements.confirmButton) elements.confirmButton.disabled = confirming || editor.isPending || state.activity !== 'idle' || !state.initialized || (!state.canConfirm && !editor.isDirty);
                    const feedback = addressFeedback ?? state.errorMessage;
                    elements.feedback.textContent = feedback ?? '';
                    elements.feedback.hidden = feedback === null;
                };
                const browser = new DirectoryBrowserController({
                    source: options.source,
                    errorResolver: { resolve: resolveBrowserErrorMessage },
                    initialSort,
                    onError: (error) => errorHandler.warn('FolderPicker', 'Folder browser operation failed', error),
                    onStateChange: (state, sort) => {
                        if (!active) return;
                        listing.render(state, sort);
                        if (state.initialized && state.activity === 'idle' && (historyRootPath === null || (options.source.type === 'workspace' && historyRootPath !== state.workspacePathResolved))) {
                            historyRootPath = state.workspacePathResolved;
                            history.resetLocation(committedLocation());
                        }
                        syncControls();
                    }
                });
                const history = new FileBrowserNavigationHistory<string>({
                    host: {
                        navigate: async (location) => {
                            navigationSucceeded = false;
                            const committed = await browser.navigateToLocation(location);
                            navigationSucceeded = committed !== null;
                            if (active && committed === null && browser.getState().activity === 'idle') elements.searchInput.value = browser.getState().query;
                            return committed;
                        },
                        navigateSameLocation: async () => {
                            navigationSucceeded = true;
                            const state = browser.getState();
                            if (state.errorMessage !== null) await browser.refresh();
                            else if (state.query) {
                                elements.searchInput.value = '';
                                browser.updateSearchInput('');
                            }
                        },
                        resetSearchOnNavigation: () => {
                            elements.searchInput.value = '';
                        }
                    },
                    buttons: { home: elements.homeButton, previous: elements.previousButton, next: elements.nextButton, up: elements.upButton },
                    initialLocation: null,
                    home: null,
                    equals: isSameFilesystemLocation,
                    parentOf: (location) => resolveFolderPickerParentLocation(browser.getState().workspacePathResolved, location)
                });
                const setAddressFeedback = (message: string | null): void => {
                    addressFeedback = message;
                    syncControls();
                };
                const navigateTo = async (location: string): Promise<boolean> => {
                    setAddressFeedback(null);
                    await history.navigate(location);
                    return navigationSucceeded;
                };
                const editor = createFolderPickerAddressEditor({
                    elements,
                    signal,
                    readLocation: committedLocation,
                    canResolveLocation: (location) => options.source.type === 'host' || browser.resolveLocation(location) !== null,
                    navigate: navigateTo,
                    setFeedback: setAddressFeedback,
                    onStateChange: () => syncControls()
                });
                const viewModeController = new FileBrowserViewMode({
                    root: elements.root,
                    button: elements.viewModeButton,
                    sortSelect: elements.sortSelect,
                    sortShell: elements.sortShell,
                    storageKey: FOLDER_PICKER_VIEW_MODE_STORAGE_KEY,
                    getIconSync,
                    labels: { list: i18n.t('fileExplorer.actions.listView'), icons: i18n.t('fileExplorer.actions.iconView') },
                    prepareCollectionViewModeChange: () => listing.prepareForViewModeChange(),
                    reapplyCollection: () => listing.render(browser.getState(), browser.getSort()),
                    onActionsChanged: () => undefined
                });
                const canNavigate = (): boolean => active && !confirming && !editor.isPending && browser.getState().initialized;
                const closeWith = (result: FolderPickerResult | null, reason: string): void => {
                    setResult(result);
                    close(reason);
                };
                const applySort = (column: FileExplorerSortColumn): void => {
                    if (!canNavigate()) return;
                    const next = resolveNextSortState(browser.getSort(), column, FILE_EXPLORER_SORT_COLUMN_DEFAULT_DIRECTIONS[column]);
                    terminateHandledPromise(browser.setSort(next.column, next.direction));
                };
                const openVirtualPath = (path: string | undefined): void => {
                    if (!canNavigate() || !path) return;
                    const location = resolveAbsolutePath(browser.getState().workspacePathResolved, path);
                    if (location !== null) terminateHandledPromise(navigateTo(location));
                };
                const confirm = async (): Promise<void> => {
                    if (browseOnly || confirming || !active || editor.isPending || !browser.getState().initialized) return;
                    confirming = true;
                    syncControls();
                    try {
                        const selectedPath = editor.isEditing ? undefined : (listing.selectedPath ?? undefined);
                        if (editor.isEditing && !(await editor.save())) return;
                        if (!active) return;
                        const selection = await browser.validateSelection(selectedPath);
                        if (selection !== null && active) closeWith(resolveFolderPickerSelection(selection), 'confirm');
                    } finally {
                        confirming = false;
                        syncControls();
                    }
                };
                if (!browseOnly)
                    bindFileBrowserRowSelection({
                        root: elements.rowsBody,
                        signal,
                        rowAction: FOLDER_PICKER_ACTION_ROW_OPEN,
                        canSelect: (row) => canNavigate() && !editor.isEditing && browser.canSelectEntry(row.dataset['path']),
                        select: (row) => listing.selectPath(row.dataset['path'] ?? null)
                    });
                bindPageActionDispatcher({
                    root: bodySlot,
                    signal,
                    label: 'FolderPicker.body',
                    isAction: isFolderPickerAction,
                    events: {
                        click: {
                            mouseButton: 'primary',
                            preventDefault: 'never',
                            ignoreFormControls: true,
                            onAction: ({ action, actionElement }): void => {
                                if (!active || confirming) return;
                                if (action === FOLDER_PICKER_ACTION_NAVIGATE_PREVIOUS) terminateHandledPromise(history.navigatePrevious());
                                else if (action === FOLDER_PICKER_ACTION_NAVIGATE_NEXT) terminateHandledPromise(history.navigateNext());
                                else if (action === FOLDER_PICKER_ACTION_NAVIGATE_UP) terminateHandledPromise(history.navigateUp());
                                else if (action === FOLDER_PICKER_ACTION_NAVIGATE_HOME) terminateHandledPromise(history.navigateHome());
                                else if (action === FOLDER_PICKER_ACTION_REFRESH && !editor.isPending) terminateHandledPromise(browser.refresh());
                                else if (action === FOLDER_PICKER_ACTION_PATH_EDIT_START && canNavigate()) editor.start();
                                else if (action === FOLDER_PICKER_ACTION_PATH_EDIT_SAVE) terminateHandledPromise(editor.save());
                                else if (action === FOLDER_PICKER_ACTION_TOGGLE_VIEW_MODE) viewModeController.toggle();
                                else if (action === FOLDER_PICKER_ACTION_ROW_OPEN || action === FOLDER_PICKER_ACTION_NAVIGATE_PATH) openVirtualPath(actionElement.dataset['path']);
                                else if (action === FOLDER_PICKER_ACTION_SORT) applySort(requireSortableColumn(FILE_EXPLORER_SORT_COLUMNS, actionElement.dataset['sort'] ?? '', 'Folder picker'));
                            }
                        },
                        keydown: {
                            preventDefault: 'never',
                            onAction: ({ event, action, actionElement }): void => {
                                if (action !== FOLDER_PICKER_ACTION_SORT || !(event instanceof KeyboardEvent) || (event.key !== 'Enter' && event.key !== ' ')) return;
                                event.preventDefault();
                                applySort(requireSortableColumn(FILE_EXPLORER_SORT_COLUMNS, actionElement.dataset['sort'] ?? '', 'Folder picker'));
                            }
                        }
                    }
                });
                elements.searchInput.addEventListener(
                    'input',
                    () => {
                        if (browser.getState().initialized && !confirming) browser.updateSearchInput(elements.searchInput.value);
                    },
                    { signal }
                );
                const handleSortSelectChange = (): void => {
                    applySort(requireSortableColumn(FILE_EXPLORER_SORT_COLUMNS, consumeRepeatableDropdownSelection(elements.sortSelect), 'Folder picker'));
                };
                elements.sortSelect.addEventListener('change', handleSortSelectChange, { signal });
                elements.rootSelect?.addEventListener(
                    'change',
                    () => {
                        const rootSelect = elements.rootSelect;
                        if (rootSelect && canNavigate() && isAbsoluteFilesystemPath(rootSelect.value)) terminateHandledPromise(navigateTo(rootSelect.value));
                    },
                    { signal }
                );
                elements.rowsBody.addEventListener(
                    'scroll',
                    () => {
                        const edges = measureScrollEdges({ position: elements.rowsBody.scrollTop, extent: elements.rowsBody.scrollHeight, viewport: elements.rowsBody.clientHeight, tolerance: 1 });
                        if (edges.atEnd && listing.isLoadedEndRendered()) terminateHandledPromise(browser.loadNextPage());
                    },
                    { signal, passive: true }
                );
                elements.cancelButton.addEventListener(
                    'click',
                    (event) => {
                        event.preventDefault();
                        closeWith(null, 'cancel');
                    },
                    { signal }
                );
                elements.confirmButton?.addEventListener(
                    'click',
                    (event) => {
                        event.preventDefault();
                        terminateHandledPromise(confirm());
                    },
                    { signal }
                );
                elements.resetButton?.addEventListener(
                    'click',
                    (event) => {
                        event.preventDefault();
                        if (!browseOnly && !confirming) closeWith({ resultType: 'reset' }, 'reset');
                    },
                    { signal }
                );
                ready = true;
                syncControls();
                terminateHandledPromise(browser.initialize({ initialVirtualPath: options.initialVirtualPath, initialAbsolutePath: options.initialAbsolutePathToBrowse }));
                return {
                    dispose: async (): Promise<void> => {
                        active = false;
                        const failures: Error[] = [];
                        runCleanupStepCollectingFailure(() => editor.dispose(), failures);
                        runCleanupStepCollectingFailure(() => history.destroy(), failures);
                        await runAsyncCleanupStepCollectingFailure(() => browser.destroy(), failures);
                        while (cleanups.length) runCleanupStepCollectingFailure(() => cleanups.pop()?.(), failures);
                        throwCollectedCleanupFailures(failures);
                    }
                };
            } catch (error) {
                const failures: Error[] = [ensureError(error)];
                while (cleanups.length) runCleanupStepCollectingFailure(() => cleanups.pop()?.(), failures);
                throw failures.length === 1 ? failures[0] : new AggregateError(failures, 'Folder picker setup failed');
            }
        }
    });
};

export { runFolderPickerModalSession };
