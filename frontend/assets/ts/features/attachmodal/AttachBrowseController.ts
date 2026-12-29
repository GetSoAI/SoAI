/* SoAI - Attachment dialog browser selection, search and preview lifetime [frontend/assets/ts/features/attachmodal/AttachBrowseController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { SequenceToken } from '@core/concurrency/sequenceToken.ts';
import { dom } from '@core/dom/dom.ts';
import { createAbortSignalScope, isAbortError } from '@core/errors/abort.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { FILE_EXPLORER_SORT_COLUMNS, FILE_EXPLORER_SORT_COLUMN_DEFAULT_DIRECTIONS } from '@core/fileexplorerbrowser/entrySorting.ts';
import { FileBrowserNavigationHistory } from '@core/fileexplorerbrowser/navigationHistory.ts';
import { parentVirtualPath } from '@core/fileexplorerbrowser/paths.ts';
import { bindFileBrowserRowSelection } from '@core/fileexplorerbrowser/rowSelectionGesture.ts';
import { CollectionRowsReveal } from '@core/collectionpage/rowsReveal.ts';
import { i18n } from '@core/i18n/index.ts';
import { setAriaBusy } from '@core/ui/controls/ariaBusy.ts';
import { requireSortableColumn, resolveNextSortState } from '@core/ui/tables/sortableTable.ts';
import type { AttachDraftListController } from '@features/attachmodal/AttachDraftListController.ts';
import { ATTACH_MODAL_ACTIONS, type AttachModalAction } from '@features/attachmodal/actions.ts';
import type { AttachBrowseConsumer } from '@features/attachmodal/browseContracts.ts';
import type { AttachBrowseResult, AttachBrowseSortState } from '@features/attachmodal/browseRecords.ts';
import { sortBrowseResults } from '@features/attachmodal/browseSorting.ts';
import { renderBrowseMessage, setBrowseFooterButtonState } from '@features/attachmodal/browseState.ts';
import { renderBrowseResultsTable, syncBrowseSelection } from '@features/attachmodal/browseTable.ts';
import type { AttachBrowseElements } from '@features/attachmodal/contracts.ts';

class AttachBrowseController<TResult extends AttachBrowseResult> {
    readonly #consumer: AttachBrowseConsumer<TResult>;
    readonly #elements: AttachBrowseElements;
    readonly #draftListController: AttachDraftListController | undefined;
    readonly #signal: AbortSignal;
    readonly #history: FileBrowserNavigationHistory<string>;
    readonly #rowsReveal: CollectionRowsReveal;
    #directory = '/';
    #active = false;
    readonly #searchSequence = new SequenceToken();
    #searchController: AbortController | null = null;
    #results: TResult[] = [];
    #sortState: AttachBrowseSortState = { column: 'name', direction: 'asc' };
    #selectedKey: string | null = null;
    #selectionGeneration = 0;
    #openGeneration = 0;

    constructor(consumer: AttachBrowseConsumer<TResult>, elements: AttachBrowseElements, signal: AbortSignal, drafts?: AttachDraftListController) {
        this.#consumer = consumer;
        this.#elements = elements;
        this.#signal = signal;
        this.#rowsReveal = new CollectionRowsReveal(elements.layout, 'tr[data-file-browser-entry]');
        this.#draftListController = drafts;
        this.#history = new FileBrowserNavigationHistory({
            host: { navigate: (path) => this.#navigate(path) },
            buttons: elements.navigation,
            initialLocation: this.#directory,
            home: this.#directory,
            equals: (first, second) => first === second,
            parentOf: (path) => (path === '/' ? null : parentVirtualPath(path))
        });
        this.#history.commitLocation(this.#directory);
        signal.addEventListener('abort', this.deactivate, { once: true });
        bindFileBrowserRowSelection({
            root: elements.results,
            signal,
            rowAction: ATTACH_MODAL_ACTIONS.BROWSE_OPEN,
            canSelect: (row) => this.#active && this.#consumer.hasOwner() && dom.resolve('.file-explorer-row-select', row) !== null,
            select: (row) => this.selectResult(row.dataset['resultKey'] ?? null, row)
        });
        this.#syncControls();
    }

    activate(): void {
        this.#active = true;
        this.#consumer.showDirectory(this.#directory);
        this.#consumer.activateWorkspace();
        this.#draftListController?.activate();
        this.#syncControls();
        this.#queueSearch('chat:attachModalBrowseSearch');
    }

    readonly deactivate = (): void => {
        this.#active = false;
        this.#rowsReveal.dispose();
        this.#searchSequence.invalidate();
        this.#consumer.deactivateWorkspace();
        this.#draftListController?.deactivate();
        this.#selectionGeneration += 1;
        this.#consumer.abortActions();
        this.#abortSearch();
        this.#syncControls();
    };

    resetWorkspace(): void {
        this.#directory = '/';
        this.#history.resetLocation(this.#directory);
        this.#consumer.showDirectory(this.#directory);
        this.handleInput();
    }

    async handleAction(action: AttachModalAction, element: HTMLElement, event: Event): Promise<void> {
        if (!this.#active || (element instanceof HTMLButtonElement && element.classList.contains('file-explorer-address-bar__navigate') && element.disabled)) return;
        const key = element.dataset['resultKey'] ?? null;
        switch (action) {
            case ATTACH_MODAL_ACTIONS.BROWSE_SELECT:
                this.selectResult(key, element, event);
                break;
            case ATTACH_MODAL_ACTIONS.BROWSE_OPEN:
                await this.openResult(key, element, event);
                break;
            case ATTACH_MODAL_ACTIONS.BROWSE_SORT:
                this.sortResults(element.dataset['sort'] ?? null);
                break;
            case ATTACH_MODAL_ACTIONS.BROWSE_CHANGE_WORKSPACE_PATH: {
                const revision = this.#searchSequence.value;
                const selected = await this.#consumer.openWorkspacePathPicker(this.#directory);
                if (selected != null && this.#active && this.#searchSequence.isActive(revision)) await this.#history.navigate(selected);
                break;
            }
            case ATTACH_MODAL_ACTIONS.BROWSE_PREVIOUS:
                await this.#history.navigatePrevious();
                break;
            case ATTACH_MODAL_ACTIONS.BROWSE_NEXT:
                await this.#history.navigateNext();
                break;
            case ATTACH_MODAL_ACTIONS.BROWSE_UP:
                await this.#history.navigateUp();
                break;
            case ATTACH_MODAL_ACTIONS.BROWSE_HOME:
                await this.#history.navigateHome();
                break;
            case ATTACH_MODAL_ACTIONS.BROWSE_REFRESH:
                this.handleInput();
                break;
            case ATTACH_MODAL_ACTIONS.BROWSE_PREVIEW:
                await this.previewSelected();
                break;
        }
    }

    handleInput(): void {
        if (!this.#active) {
            return;
        }
        this.#invalidateResultActions();
        this.#selectedKey = null;
        this.#results = [];
        this.#syncControls();
        this.#queueSearch('chat:attachModalBrowseSearchInput');
    }

    readonly selectResult = (resultKey: string | null, actionElement: HTMLElement, event?: Event): void => {
        if (!this.#active || this.#searchController !== null || resultKey === null) return;
        const result = this.#resultByKey(resultKey);
        if (result === null || result.directory?.attachable === false) {
            return;
        }
        const checkboxToggled = actionElement instanceof HTMLInputElement && actionElement.type === 'checkbox';
        const modifierToggled = event instanceof MouseEvent && (event.ctrlKey || event.metaKey);
        const nextSelectedKey = (checkboxToggled || modifierToggled) && this.#selectedKey === resultKey ? null : resultKey;
        if (this.#selectedKey !== nextSelectedKey) {
            this.#selectionGeneration += 1;
        }
        this.#selectedKey = nextSelectedKey;
        syncBrowseSelection(this.#elements.results, nextSelectedKey);
        this.#syncControls();
    };

    async openResult(resultKey: string | null, actionElement: HTMLElement, event: Event): Promise<void> {
        if (!this.#active || this.#searchController !== null || resultKey === null) {
            return;
        }
        if (event instanceof MouseEvent && (event.ctrlKey || event.metaKey)) {
            this.selectResult(resultKey, actionElement, event);
            return;
        }
        const result = this.#resultByKey(resultKey);
        if (result === null) {
            return;
        }
        if (result.directory !== undefined) {
            await this.#history.navigate(result.directory.path);
            return;
        }
        this.#openGeneration += 1;
        const intake = this.#consumer.captureScope();
        this.#consumer.abortActions();
        const openGeneration = this.#openGeneration;
        if (!this.#consumer.hasOwner()) {
            return;
        }
        await this.#consumer.preview(result, () => intake.isCurrent() && this.#isCurrentOpen(openGeneration, result.key));
    }

    sortResults(column: string | null): void {
        if (!this.#active || column === null) {
            return;
        }
        const sortColumn = requireSortableColumn(FILE_EXPLORER_SORT_COLUMNS, column, 'chat attach browse');
        this.#sortState = resolveNextSortState(this.#sortState, sortColumn, FILE_EXPLORER_SORT_COLUMN_DEFAULT_DIRECTIONS[sortColumn]);
        if (this.#results.length > 0) this.#renderResults(true);
    }

    async previewSelected(): Promise<void> {
        const selected = this.#selectedResult();
        if (selected === null) {
            return;
        }
        const selectionGeneration = this.#selectionGeneration;
        if (!this.#consumer.hasOwner()) {
            return;
        }
        const intake = this.#consumer.captureScope();
        this.#consumer.abortActions();
        await this.#consumer.preview(selected, () => intake.isCurrent() && this.#isCurrentSelection(selectionGeneration, selected.key));
    }

    async attachSelected(): Promise<boolean> {
        const selected = this.#selectedResult();
        if (selected === null) {
            return false;
        }
        const selectionGeneration = this.#selectionGeneration;
        if (!this.#consumer.hasOwner()) {
            return false;
        }
        const intake = this.#consumer.captureScope();
        this.#consumer.abortActions();
        return await this.#consumer.attach(selected, () => intake.isCurrent() && this.#isCurrentSelection(selectionGeneration, selected.key));
    }

    #invalidateResultActions(): void {
        this.#selectionGeneration += 1;
        this.#openGeneration += 1;
        this.#consumer.abortActions();
    }

    #abortSearch(): void {
        const controller = this.#searchController;
        this.#searchController = null;
        controller?.abort();
    }

    #selectedResult(): TResult | null {
        return this.#searchController === null ? this.#resultByKey(this.#selectedKey) : null;
    }

    #resultByKey(key: string | null): TResult | null {
        return this.#results.find((result) => result.key === key) ?? null;
    }

    #syncControls(): void {
        const loading = this.#searchController !== null;
        const navigationLocked = !this.#active || loading || !this.#consumer.hasOwner();
        this.#history.setBusy(navigationLocked);
        this.#elements.refreshButton.disabled = navigationLocked;
        this.#elements.results.inert = loading;
        setAriaBusy(this.#elements.results, loading);
        const enabled = this.#selectedResult() !== null;
        setBrowseFooterButtonState(this.#elements.previewButton, this.#active, enabled);
        setBrowseFooterButtonState(this.#elements.attachButton, this.#active, enabled);
    }

    #renderResults(animateReorder: boolean, reveal = false): void {
        renderBrowseResultsTable(this.#elements.results, sortBrowseResults(this.#results, this.#sortState), { path: this.#directory, selectedKey: this.#selectedKey, sortState: this.#sortState, animateReorder, isSearch: this.#elements.searchInput.value.trim() !== '', reveal: reveal ? this.#rowsReveal : undefined });
    }

    #queueSearch(operation: string): void {
        this.#abortSearch();
        const generation = this.#searchSequence.next();
        const acquisition = this.#consumer.captureSearch();
        const path = this.#directory;
        this.#consumer.run(operation, async () => {
            await this.#search(acquisition, generation, path);
        });
    }

    async #navigate(path: string): Promise<string | null> {
        if (!this.#active || !this.#consumer.hasOwner()) return null;
        const input = this.#elements.searchInput;
        const previousQuery = input.value;
        input.value = '';
        this.#invalidateResultActions();
        this.#abortSearch();
        const generation = this.#searchSequence.next();
        try {
            return await this.#search(this.#consumer.captureSearch(), generation, path);
        } finally {
            if (this.#active && this.#searchSequence.isActive(generation) && this.#directory !== path) input.value = previousQuery;
        }
    }

    async #search(acquisition: ReturnType<AttachBrowseConsumer<TResult>['captureSearch']>, generation: number, path: string): Promise<string | null> {
        if (!this.#active || this.#signal.aborted || !this.#searchSequence.isActive(generation)) return null;
        const controller = new AbortController();
        const scope = createAbortSignalScope([this.#signal, controller.signal]);
        this.#searchController = controller;
        this.#syncControls();
        const navigating = path !== this.#directory;
        try {
            const query = this.#elements.searchInput.value.trim();
            if (!navigating) renderBrowseMessage(this.#elements.results, query ? i18n.t('search.status.searching') : i18n.t('statusCatalog.default.loading'), true);
            const outcome = await acquisition.search(query, path, scope.signal);
            if (!this.#isCurrent(generation, scope.signal) || this.#elements.searchInput.value.trim() !== query) return null;
            if (outcome.type === 'superseded') {
                if (outcome.refresh) this.resetWorkspace();
                else {
                    this.#results = [];
                    this.#selectedKey = null;
                    this.#elements.results.replaceChildren();
                }
                return null;
            }
            if (outcome.type === 'no-owner') {
                this.#results = [];
                this.#selectedKey = null;
                renderBrowseMessage(this.#elements.results, i18n.t('chat.attachModal.browseNeedsConversation'));
                return null;
            }
            const nextSelectedKey = path === this.#directory && outcome.results.some((result) => result.key === this.#selectedKey) ? this.#selectedKey : null;
            this.#directory = path;
            this.#consumer.showDirectory(path);
            this.#results = outcome.results;
            if (nextSelectedKey !== this.#selectedKey) this.#selectionGeneration += 1;
            this.#selectedKey = nextSelectedKey;
            this.#renderResults(false, navigating);
            return path;
        } catch (error) {
            if (!this.#isCurrent(generation, scope.signal) || isAbortError(error)) return null;
            if (!navigating && this.#results.length > 0) this.#renderResults(false);
            else if (!navigating) this.#elements.results.replaceChildren();
            throw ensureError(error);
        } finally {
            if (this.#searchController === controller) {
                this.#searchController = null;
                this.#syncControls();
            }
            scope.cleanup();
        }
    }

    #isCurrent(generation: number, signal: AbortSignal): boolean {
        return this.#active && !this.#signal.aborted && !signal.aborted && this.#searchSequence.isActive(generation);
    }

    #isCurrentSelection(selectionGeneration: number, resultKey: string): boolean {
        return this.#active && !this.#signal.aborted && selectionGeneration === this.#selectionGeneration && this.#selectedKey === resultKey;
    }

    #isCurrentOpen(openGeneration: number, resultKey: string): boolean {
        return this.#active && !this.#signal.aborted && openGeneration === this.#openGeneration && this.#resultByKey(resultKey) !== null;
    }
}

export { AttachBrowseController };
