/* SoAI - Shared file explorer browser service [frontend/assets/ts/core/fileexplorerbrowser/service.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isAbortError, raceWithAbortSignal } from '@core/errors/abort.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { getWindow } from '@core/environment/public.ts';
import { initializeHostLocation, initializeWorkspaceLocation, type DirectoryBrowserInitialization, type DirectoryBrowserInitializationContext } from '@core/fileexplorerbrowser/directoryBrowserInitialization.ts';
import { DirectoryBrowserListings, validateDirectoryLocation, type DirectoryBrowserListing } from '@core/fileexplorerbrowser/directoryBrowserListing.ts';
import { projectDirectoryBrowserState } from '@core/fileexplorerbrowser/directoryBrowserState.ts';
import type { FileExplorerSortColumn } from '@core/fileexplorerbrowser/entrySorting.ts';
import { isSameFilesystemLocation, normalizeVirtualPathSegments, resolveAbsolutePath, resolveVirtualPathFromAbsolute, toVirtualPath } from '@core/fileexplorerbrowser/paths.ts';
import type { DirectoryBrowserActivity, DirectoryBrowserPendingTarget, DirectoryBrowserState, FileBrowserErrorResolver, FileBrowserSource } from '@core/fileexplorerbrowser/types.ts';
import { LifecycleScope, type LifecycleRun } from '@core/lifecycle/lifecycleScope.ts';
import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import { REMOTE_SEARCH_DEBOUNCE_MS } from '@core/search/searchDebounce.ts';
import { normalizeSearchDisplayQuery } from '@core/search/searchQuery.ts';
import { monotonicMs } from '@core/time/clock.ts';
import { createDebouncedHandler } from '@core/timers/scheduledHandlers.ts';
import type { SortState } from '@core/ui/tables/sortableTable.ts';

interface DirectoryBrowserControllerOptions {
    source: FileBrowserSource;
    errorResolver: FileBrowserErrorResolver;
    initialSort?: SortState<FileExplorerSortColumn>;
    listingIdFactory?: () => string;
    onError?: (error: Error) => void;
    onStateChange: (state: DirectoryBrowserState, sort: SortState<FileExplorerSortColumn>) => void;
}

interface DirectoryBrowserSelection {
    readonly rootPath: string;
    readonly path: string;
}

class DirectoryBrowserController {
    readonly #source: FileBrowserSource;
    readonly #errorResolver: FileBrowserErrorResolver;
    readonly #onError: ((error: Error) => void) | null;
    readonly #onStateChange: (state: DirectoryBrowserState, sort: SortState<FileExplorerSortColumn>) => void;
    readonly #intent = new LifecycleScope();
    readonly #listings: DirectoryBrowserListings;
    readonly #searchDebounce: ReturnType<typeof createDebouncedHandler<[]>>;
    #openFailure: Error | null = null;
    #initialization: DirectoryBrowserInitialization = {};
    #activity: DirectoryBrowserActivity = 'idle';
    #pendingTarget: DirectoryBrowserPendingTarget | null = null;
    #pendingQuery: string | null = null;
    #searchRun: LifecycleRun | null = null;
    #intentError: string | null = null;
    #intentRevision = 0;
    #locationRevision = 0;
    #rootPaths: readonly string[] = [];
    #disposal: Promise<void> | null = null;
    #state: DirectoryBrowserState;

    constructor(options: DirectoryBrowserControllerOptions) {
        this.#source = options.source;
        this.#errorResolver = options.errorResolver;
        this.#onError = options.onError ?? null;
        this.#onStateChange = options.onStateChange;
        this.#listings = new DirectoryBrowserListings({
            source: options.source,
            errorResolver: options.errorResolver,
            listingIdFactory: options.listingIdFactory,
            initialSort: options.initialSort ?? { column: 'name', direction: 'asc' },
            onCommittedState: (rootChanged) => {
                if (rootChanged) this.#locationRevision += 1;
                this.#publish();
            },
            onError: (error) => this.#reportError(error)
        });
        const hostWindow = getWindow();
        this.#searchDebounce = createDebouncedHandler<[]>(() => this.#flushSearch(), REMOTE_SEARCH_DEBOUNCE_MS, { setTimer: (callback, delayMs) => hostWindow.setTimeout(callback, delayMs), clearTimer: (timerId) => hostWindow.clearTimeout(timerId), nowMs: monotonicMs });
        this.#state = this.#project();
    }

    getState(): DirectoryBrowserState {
        return this.#state;
    }

    getSort(): SortState<FileExplorerSortColumn> {
        return this.#listings.sort;
    }

    async initialize(initialization: DirectoryBrowserInitialization = {}): Promise<void> {
        if (this.#disposal) return;
        this.#initialization = initialization;
        const run = this.#beginIntent('initializing');
        const context: DirectoryBrowserInitializationContext = {
            signal: run.signal,
            isCurrent: () => this.#intent.isCurrent(run),
            setRoots: (rootPaths) => {
                this.#rootPaths = rootPaths;
            },
            locate: (location) => this.#locateTarget(run, location),
            open: async (target) => {
                this.#pendingTarget = target;
                this.#publish();
                return await this.#openListing(run, target);
            },
            takeOpenFailure: () => this.#openFailure,
            retainFailure: (failure) => this.#reportFailure(failure)
        };
        await this.#finishIntent(run, async () => {
            if (this.#source.type === 'host') await initializeHostLocation(context, this.#source, initialization.initialAbsolutePath);
            else await initializeWorkspaceLocation(context, this.#source, initialization);
        });
    }

    async refresh(): Promise<void> {
        if (this.#disposal) return;
        const committed = this.#listings.committed;
        if (!committed) {
            await this.initialize(this.#initialization);
            return;
        }
        const visibleQuery = this.#pendingQuery;
        const run = this.#beginIntent(visibleQuery === null ? 'refreshing' : 'searching', null, visibleQuery);
        if (visibleQuery !== null) {
            await this.#runSearch(run, committed, visibleQuery);
            return;
        }
        await this.#finishIntent(run, async () => {
            await committed.controller.refresh();
        });
    }

    resolveLocation(location: string): DirectoryBrowserPendingTarget | null {
        const knownRoot = this.#rootPaths.find((rootPath) => isSameFilesystemLocation(rootPath, location));
        if (knownRoot !== undefined) return { rootPath: knownRoot, path: '/' };
        const rootPath = this.#listings.committed?.rootPath ?? null;
        if (rootPath === null) return null;
        const mapped = resolveVirtualPathFromAbsolute(rootPath, location);
        const path = mapped === null ? null : normalizeVirtualPathSegments(mapped);
        return path === null ? null : { rootPath, path };
    }

    async navigateToLocation(location: string): Promise<string | null> {
        if (this.#disposal || !this.#listings.committed) return null;
        const target = this.resolveLocation(location);
        if (target === null && this.#source.type !== 'host') return null;
        const run = this.#beginIntent('navigating', target);
        let committedLocation: string | null = null;
        await this.#finishIntent(run, async () => {
            const resolved = target ?? (await this.#locateTarget(run, location));
            if (resolved !== null && (await this.#openListing(run, resolved))) committedLocation = resolveAbsolutePath(this.#listings.committed?.rootPath ?? null, this.#listings.committed?.controller.getState().currentPath ?? '/');
        });
        return committedLocation;
    }

    updateSearchInput(value: string): void {
        const committed = this.#listings.committed;
        if (this.#disposal || !committed) return;
        const query = normalizeSearchDisplayQuery(value);
        const listingState = committed.controller.getState();
        const unchanged = query === listingState.query && !listingState.isLoading && listingState.errorMessage === null;
        const run = this.#beginIntent(unchanged ? 'idle' : 'searching', null, unchanged ? null : query);
        if (unchanged) {
            this.#completeIntent(run);
            return;
        }
        if (query) this.#searchDebounce();
        else terminateHandledPromise(this.#runSearch(run, committed, ''));
    }

    async setSort(column: FileExplorerSortColumn, direction: SortState<FileExplorerSortColumn>['direction']): Promise<void> {
        if (this.#disposal) return;
        this.#listings.sort = { column, direction };
        this.#publish();
        await this.#observeListing(this.#listings.committed?.controller.setSort(column, direction));
    }

    async loadNextPage(): Promise<void> {
        if (this.#disposal || this.#pendingQuery !== null) return;
        await this.#observeListing(this.#listings.committed?.controller.loadNextPage());
    }

    canSelectEntry(path: string | undefined): boolean {
        return this.#state.canConfirm && this.#state.entries.some((entry) => entry.isDirectory && entry.path === path);
    }

    async validateSelection(selectedPath?: string): Promise<DirectoryBrowserSelection | null> {
        const committed = this.#listings.committed;
        if (this.#disposal || !committed || !this.#state.canConfirm || committed.rootPath === null) return null;
        if (selectedPath !== undefined && !this.canSelectEntry(selectedPath)) return null;
        const rootPath = committed.rootPath;
        const path = selectedPath ?? committed.controller.getState().currentPath;
        const locationRevision = this.#locationRevision;
        const run = this.#beginIntent('validating');
        let selection: DirectoryBrowserSelection | null = null;
        await this.#finishIntent(run, async () => {
            await validateDirectoryLocation(this.#source, rootPath, path, run.signal);
            if (this.#intent.isCurrent(run) && locationRevision === this.#locationRevision && committed === this.#listings.committed) selection = { rootPath, path };
        });
        return selection;
    }

    destroy(): Promise<void> {
        if (this.#disposal) return this.#disposal;
        this.#searchDebounce.cancel();
        this.#intent.abort('directory-browser-destroyed');
        this.#disposal = this.#listings.destroy();
        return this.#disposal;
    }

    async #locateTarget(run: LifecycleRun, location: string): Promise<DirectoryBrowserPendingTarget> {
        if (this.#source.type !== 'host') throw new Error('Host location requires a host browser source.');
        const located = await raceWithAbortSignal(this.#source.api.locate(location, { signal: run.signal }), run.signal);
        if (this.#intent.isCurrent(run) && !this.#rootPaths.some((rootPath) => isSameFilesystemLocation(rootPath, located.rootPath))) this.#rootPaths = [...this.#rootPaths, located.rootPath];
        return { rootPath: located.rootPath, path: toVirtualPath(located.path) };
    }

    async #openListing(run: LifecycleRun, target: DirectoryBrowserPendingTarget): Promise<boolean> {
        this.#openFailure = null;
        const outcome = await this.#listings.open(target, () => this.#intent.isCurrent(run));
        if (outcome.type === 'committed') {
            this.#locationRevision += 1;
            this.#intentError = null;
            return true;
        }
        if (outcome.type === 'failed') {
            this.#openFailure = outcome.failure;
            this.#reportFailure(outcome.failure);
        }
        return false;
    }

    #flushSearch(): void {
        const run = this.#searchRun;
        const committed = this.#listings.committed;
        if (run && committed && this.#pendingQuery !== null && this.#intent.isCurrent(run)) terminateHandledPromise(this.#runSearch(run, committed, this.#pendingQuery));
    }

    async #runSearch(run: LifecycleRun, committed: DirectoryBrowserListing, query: string): Promise<void> {
        this.#searchDebounce.cancel();
        await this.#finishIntent(run, async () => {
            await (query ? committed.controller.search(query, { force: true }) : committed.controller.clearSearch());
        });
    }

    async #observeListing(operation: Promise<boolean | void> | undefined): Promise<void> {
        try {
            await operation;
        } catch (error) {
            const failure = ensureError(error);
            if (!this.#disposal && !isAbortError(failure)) this.#reportFailure(failure);
        }
    }

    #beginIntent(activity: DirectoryBrowserActivity, target: DirectoryBrowserPendingTarget | null = null, pendingQuery: string | null = null): LifecycleRun {
        this.#searchDebounce.cancel();
        this.#intentError = null;
        const run = this.#intent.begin('directory-browser-superseded');
        this.#listings.retireCandidate();
        this.#intentRevision += 1;
        this.#activity = activity;
        this.#pendingTarget = target;
        this.#pendingQuery = pendingQuery;
        this.#searchRun = pendingQuery === null ? null : run;
        this.#publish();
        return run;
    }

    async #finishIntent(run: LifecycleRun, operation: () => Promise<void>): Promise<void> {
        try {
            await operation();
        } catch (error) {
            if (this.#intent.isCurrent(run)) this.#reportFailure(ensureError(error));
        }
        this.#completeIntent(run);
    }

    #completeIntent(run: LifecycleRun): void {
        if (!this.#intent.isCurrent(run)) return;
        this.#intent.complete(run);
        this.#activity = 'idle';
        this.#pendingTarget = null;
        this.#pendingQuery = null;
        this.#searchRun = null;
        this.#publish();
    }

    #reportFailure(failure: Error): void {
        this.#intentError = this.#errorResolver.resolve(failure);
        this.#reportError(failure);
    }

    #reportError(error: Error): void {
        if (!isAbortError(error)) this.#onError?.(error);
    }

    #project(): DirectoryBrowserState {
        return projectDirectoryBrowserState({
            listing: this.#listings.committed?.controller.getState() ?? null,
            rootPath: this.#listings.committed?.rootPath ?? null,
            sort: this.#listings.sort,
            activity: this.#activity,
            pendingTarget: this.#pendingTarget,
            pendingQuery: this.#pendingQuery,
            intentError: this.#intentError,
            intentRevision: this.#intentRevision,
            locationRevision: this.#locationRevision,
            rootPaths: this.#rootPaths
        });
    }

    #publish(): void {
        if (this.#disposal) return;
        this.#state = this.#project();
        this.#onStateChange(this.#state, this.getSort());
    }
}

export { DirectoryBrowserController };
export type { DirectoryBrowserControllerOptions, DirectoryBrowserInitialization, DirectoryBrowserSelection };
