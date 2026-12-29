/* SoAI - Shared file browser bounded table rows renderer [frontend/assets/ts/core/fileexplorerbrowser/rowsRenderer.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { areCollectionCardRevealAnimationsDisabled, clearCollectionCardRevealHydrating, clearCollectionCardRevealTarget, isCollectionCardRevealHydrating, markCollectionCardRevealHydrating } from '@core/collectionpage/cardReveal.ts';
import { BoundedCollectionRenderer } from '@core/data/boundedcollectionrenderer/public.ts';
import { setAriaBusy } from '@core/ui/controls/ariaBusy.ts';
import { dom } from '@core/dom/dom.ts';
import { createHtmlTableRow } from '@core/dom/html.ts';
import type { FileBrowserGetIconSync, FileBrowserRowActions, FileBrowserRowLabels } from '@core/fileexplorerbrowser/chromeContracts.ts';
import { parentVirtualPath } from '@core/fileexplorerbrowser/paths.ts';
import { renderFileBrowserEntryRowMarkup, renderFileBrowserLoadingRowMarkup, renderFileBrowserMessageRowMarkup, renderFileBrowserParentRowMarkup } from '@core/fileexplorerbrowser/rowMarkup.ts';
import type { FileBrowserEntry } from '@core/fileexplorerbrowser/types.ts';
import { TimeoutTimer } from '@core/timers/timeoutTimer.ts';
import { createDeferred, type Deferred } from '@core/runtime/deferred.ts';
import type { TrustedHtml } from '@core/security/public.ts';

type FileBrowserRenderedRow = { id: string; variant: 'empty' } | { id: string; variant: 'error'; message: string } | { id: string; variant: 'entry'; entry: FileBrowserEntry } | { id: string; variant: 'loading'; label: string } | { id: string; variant: 'parent'; path: string };

interface FileBrowserRowsRendererOptions {
    rowsBody: HTMLTableSectionElement;
    actions: FileBrowserRowActions;
    labels: FileBrowserRowLabels;
    getIconSync: FileBrowserGetIconSync;
    isRecentEntry: (entry: FileBrowserEntry) => boolean;
    revealRows: (rows?: readonly HTMLElement[]) => void;
    armCommittedRows: (rows: readonly HTMLElement[]) => void;
    onCommit: () => void;
    onError: (error: Error) => void;
}

interface FileBrowserRowsUpdate {
    entries: readonly FileBrowserEntry[];
    currentPath: string;
    parentPath?: string | null | undefined;
    locationRevision?: number | undefined;
    isLoading: boolean;
    isSearching?: boolean;
    sessionRevision?: number;
    isLoadingMore: boolean;
    loadingLabel: string;
    resetScroll: boolean;
    animateLayout?: boolean | undefined;
    errorMessage?: string | null | undefined;
}

const EMPTY_ROW_ID = 'file-explorer:empty';
const ERROR_ROW_ID = 'file-explorer:error';
const LOADING_ROW_ID = 'file-explorer:loading';
const PARENT_ROW_ID = 'file-explorer:parent';
const LOADING_ROW_DELAY_MS = 250;
const entryRowId = (path: string): string => `file-explorer:entry:${path}`;

class FileBrowserRowsRenderer {
    readonly #rowsBody: HTMLTableSectionElement;
    readonly #actions: FileBrowserRowActions;
    readonly #labels: FileBrowserRowLabels;
    readonly #getIconSync: FileBrowserGetIconSync;
    readonly #isRecentEntry: (entry: FileBrowserEntry) => boolean;
    readonly #renderer: BoundedCollectionRenderer<FileBrowserRenderedRow>;
    #isLoading = false;
    #isLoadingMore = false;
    #loadingLabel: string;
    #loadedEndRendered = false;
    #loadedEndWaiter: Deferred<boolean> | null = null;
    #loadingRowTimer: TimeoutTimer | null = null;
    #showLoadingRow = false;
    #loadingSessionRevision: number | null = null;
    #latestUpdate: FileBrowserRowsUpdate | null = null;
    #renderedPath: string | null = null;
    #locationRevision: number | undefined = undefined;
    #revealOnCommit = false;
    #rowIds: readonly string[] = [];
    #rowSignatures: ReadonlyMap<string, string> = new Map();

    constructor(options: FileBrowserRowsRendererOptions) {
        this.#rowsBody = options.rowsBody;
        this.#actions = options.actions;
        this.#labels = options.labels;
        this.#loadingLabel = options.labels.loading;
        this.#getIconSync = options.getIconSync;
        this.#isRecentEntry = options.isRecentEntry;
        this.#renderer = new BoundedCollectionRenderer<FileBrowserRenderedRow>({
            resolveContainer: () => this.#rowsBody,
            renderItem: (row) => this.#renderRow(row),
            resolveItemIdentifier: (element) => element.dataset['fileExplorerRowId'] ?? null,
            loadingLabel: () => this.#loadingLabel,
            keepContainerVisibleWhenEmpty: true,
            patchMountedItems: true,
            viewModeRevealSelection: 'all-visible',
            mountedItemState: { preservedClassNames: new Set(['file-explorer-row--deeplink-highlight']), preservedAttributeNames: new Set(['data-file-preview-loading', 'aria-busy', 'style']) },
            onCommit: (context) => {
                const viewModeRevealPending = isCollectionCardRevealHydrating(this.#rowsBody);
                clearCollectionCardRevealHydrating(this.#rowsBody);
                if (!this.#isLoadingMore) {
                    this.#loadedEndRendered = !this.#isLoading && context.rangeEnd === context.totalCount;
                }
                if (this.#loadedEndRendered) this.#settleLoadedEndWaiter(true);
                setAriaBusy(this.#rowsBody, this.#isLoading || this.#isLoadingMore);
                if (!this.#isLoading) {
                    if (this.#revealOnCommit) {
                        this.#revealOnCommit = false;
                        options.revealRows();
                    } else if (viewModeRevealPending) {
                        options.revealRows(context.enteringElements);
                    } else {
                        options.armCommittedRows(context.enteringElements);
                    }
                }
                options.onCommit();
            },
            onError: (error) => {
                clearCollectionCardRevealHydrating(this.#rowsBody);
                this.#settleLoadedEndWaiter(false);
                options.onError(error);
            }
        });
    }

    update(input: FileBrowserRowsUpdate): void {
        const previous = this.#latestUpdate;
        this.#latestUpdate = input;
        if (input.locationRevision !== this.#locationRevision) {
            this.#locationRevision = input.locationRevision;
            this.#renderedPath = null;
        }
        if (input.isLoading) this.#settleLoadedEndWaiter(false);
        if (input.isLoading) {
            if (input.sessionRevision !== undefined && this.#loadingSessionRevision !== input.sessionRevision) {
                const continuingSearch = input.isSearching && previous?.isSearching && previous.isLoading && input.currentPath === previous.currentPath && input.locationRevision === previous.locationRevision;
                if (!continuingSearch) this.#cancelLoadingRow();
                this.#loadingSessionRevision = input.sessionRevision;
            }
            this.#scheduleLoadingRow();
        } else {
            this.#cancelLoadingRow();
            this.#loadingSessionRevision = null;
        }
        if (this.#renderedPath !== input.currentPath) {
            this.#renderedPath = input.currentPath;
            this.#revealOnCommit = true;
        }
        const rows = this.#buildRows(input);
        const rowIds = rows.map((row) => row.id);
        const rowSignatures = new Map(rows.map((row) => [row.id, this.#rowSignature(row)]));
        const dirtyIds = rowIds.filter((identifier) => {
            const previous = this.#rowSignatures.get(identifier);
            return previous !== undefined && previous !== rowSignatures.get(identifier);
        });
        const sequenceChanged = rowIds.length !== this.#rowIds.length || rowIds.some((identifier, index) => identifier !== this.#rowIds[index]);
        this.#isLoading = input.isLoading;
        this.#isLoadingMore = input.isLoadingMore;
        this.#loadingLabel = input.loadingLabel;
        if (sequenceChanged) this.#loadedEndRendered = false;
        this.#rowIds = rowIds;
        this.#rowSignatures = rowSignatures;
        this.#renderer.update({
            ids: rowIds,
            lookup: new Map(rows.map((row) => [row.id, row])),
            dirtyIds,
            resetScroll: input.resetScroll,
            animateLayout: input.animateLayout === true
        });
        setAriaBusy(this.#rowsBody, this.#isLoading || this.#isLoadingMore);
    }

    isLoadedEndRendered(): boolean {
        return !this.#isLoadingMore && this.#loadedEndRendered;
    }

    async waitForLoadedEnd(): Promise<boolean> {
        if (this.isLoadedEndRendered()) return true;
        this.#loadedEndWaiter ??= createDeferred<boolean>();
        return await this.#loadedEndWaiter.promise;
    }

    prepareForViewModeChange(): void {
        this.#renderer.prepareForViewModeChange();
        for (const row of dom.resolveAll(':scope > .entering', this.#rowsBody)) {
            if (row instanceof HTMLElement) clearCollectionCardRevealTarget(row);
        }
        if (!areCollectionCardRevealAnimationsDisabled(this.#rowsBody)) markCollectionCardRevealHydrating(this.#rowsBody);
    }

    async revealPath(path: string): Promise<boolean> {
        return await this.#renderer.reveal(this.#scopedRowId(entryRowId(path)));
    }

    dispose(): void {
        this.#cancelLoadingRow();
        this.#settleLoadedEndWaiter(false);
        this.#renderer.dispose();
        clearCollectionCardRevealHydrating(this.#rowsBody);
        setAriaBusy(this.#rowsBody, false);
        this.#rowIds = [];
        this.#rowSignatures = new Map();
        this.#latestUpdate = null;
        this.#loadingSessionRevision = null;
        this.#renderedPath = null;
        this.#locationRevision = undefined;
        this.#revealOnCommit = false;
    }

    #scopedRowId(identifier: string): string {
        return this.#locationRevision === undefined ? identifier : `${String(this.#locationRevision)}:${identifier}`;
    }

    #buildRows(input: FileBrowserRowsUpdate): FileBrowserRenderedRow[] {
        if (input.isLoading) return this.#showLoadingRow ? [{ id: this.#scopedRowId(LOADING_ROW_ID), variant: 'loading', label: input.loadingLabel }] : [];
        const rows: FileBrowserRenderedRow[] = [];
        const parentPath = input.parentPath === undefined ? (input.currentPath === '/' ? null : parentVirtualPath(input.currentPath)) : input.parentPath;
        if (parentPath !== null) {
            rows.push({
                id: this.#scopedRowId(PARENT_ROW_ID),
                variant: 'parent',
                path: parentPath
            });
        }
        for (const entry of input.entries) {
            rows.push({ id: this.#scopedRowId(entryRowId(entry.path)), variant: 'entry', entry });
        }
        if (input.entries.length === 0 && input.errorMessage) {
            rows.push({ id: this.#scopedRowId(ERROR_ROW_ID), variant: 'error', message: input.errorMessage });
        } else if (input.entries.length === 0) {
            rows.push({ id: this.#scopedRowId(EMPTY_ROW_ID), variant: 'empty' });
        }
        return rows;
    }

    #scheduleLoadingRow(): void {
        if (this.#showLoadingRow || this.#loadingRowTimer !== null) return;
        this.#loadingRowTimer = new TimeoutTimer(LOADING_ROW_DELAY_MS, () => {
            this.#loadingRowTimer = null;
            if (!this.#latestUpdate?.isLoading) return;
            this.#showLoadingRow = true;
            this.update(this.#latestUpdate);
        });
        this.#loadingRowTimer.start();
    }

    #cancelLoadingRow(): void {
        if (this.#loadingRowTimer !== null) {
            this.#loadingRowTimer.stop();
            this.#loadingRowTimer = null;
        }
        this.#showLoadingRow = false;
    }

    #renderRow(row: FileBrowserRenderedRow): HTMLTableRowElement {
        let markup: TrustedHtml;
        if (row.variant === 'entry') {
            markup = renderFileBrowserEntryRowMarkup(row.entry, this.#actions, this.#getIconSync, this.#isRecentEntry);
        } else if (row.variant === 'parent') {
            markup = renderFileBrowserParentRowMarkup(row.path, this.#labels.parent, this.#actions, this.#getIconSync);
        } else if (row.variant === 'loading') {
            markup = renderFileBrowserLoadingRowMarkup(row.label);
        } else if (row.variant === 'error') {
            markup = renderFileBrowserMessageRowMarkup(row.message, 'error', this.#actions);
        } else {
            markup = renderFileBrowserMessageRowMarkup(this.#labels.empty, 'empty', this.#actions);
        }
        const element = createHtmlTableRow({
            documentRef: this.#rowsBody.ownerDocument,
            html: markup,
            context: this.#rowsBody
        });
        element.dataset['fileExplorerRowId'] = row.id;
        return element;
    }

    #settleLoadedEndWaiter(loadedEndReached: boolean): void {
        this.#loadedEndWaiter?.resolve(loadedEndReached);
        this.#loadedEndWaiter = null;
    }

    #rowSignature(row: FileBrowserRenderedRow): string {
        if (row.variant === 'entry') {
            const entry = row.entry;
            return JSON.stringify([entry.name, entry.isDirectory, entry.size, entry.modifiedAt, entry.modifiedAtTimestamp, entry.mimeType, entry.permissions, this.#isRecentEntry(entry)]);
        }
        if (row.variant === 'parent') return row.path;
        if (row.variant === 'error') return `${row.variant}:${row.message}`;
        return row.variant === 'loading' ? `${row.variant}:${row.label}` : row.variant;
    }
}

export { FileBrowserRowsRenderer };
export type { FileBrowserRowsRendererOptions, FileBrowserRowsUpdate };
