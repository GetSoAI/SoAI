/* SoAI - Directory browser listing authority binding [frontend/assets/ts/core/fileexplorerbrowser/directoryBrowserListing.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { TIMEOUTS } from '@core/constants.ts';
import { raceWithAbortSignal, runWithAbortSignalScope } from '@core/errors/abort.ts';
import { ensureError } from '@core/errors/coerce.ts';
import type { DirectoryListingApi, DirectoryListingReleaseRecovery } from '@core/fileexplorerbrowser/directoryListingContracts.ts';
import { DirectoryListingController } from '@core/fileexplorerbrowser/directoryListingController.ts';
import type { FileExplorerSortColumn } from '@core/fileexplorerbrowser/entrySorting.ts';
import { isSameFilesystemLocation, resolveAbsolutePath, toVirtualPath } from '@core/fileexplorerbrowser/paths.ts';
import type { DirectoryBrowserPendingTarget, FileBrowserErrorResolver, FileBrowserSource, FileBrowserTaskObserver } from '@core/fileexplorerbrowser/types.ts';
import { withAbortableTimeout } from '@core/primitives/withAbortableTimeout.ts';
import type { SortState } from '@core/ui/tables/sortableTable.ts';

interface DirectoryBrowserListing {
    readonly controller: DirectoryListingController;
    readonly sort: SortState<FileExplorerSortColumn>;
    rootPath: string | null;
    failure: Error | null;
}

interface DirectoryBrowserListingsOptions {
    readonly source: FileBrowserSource;
    readonly errorResolver: FileBrowserErrorResolver;
    readonly listingIdFactory: (() => string) | undefined;
    readonly initialSort: SortState<FileExplorerSortColumn>;
    readonly onCommittedState: (rootChanged: boolean) => void;
    readonly onError: (error: Error) => void;
}

type DirectoryBrowserOpenOutcome = { readonly type: 'committed' } | { readonly type: 'superseded' } | { readonly type: 'failed'; readonly failure: Error };

const createDirectoryBrowserListingApi = (source: FileBrowserSource, rootPath: string | null): DirectoryListingApi => {
    if (source.type === 'workspace') return source.api;
    if (rootPath === null) throw new Error('Host directory listings require an explicit root.');
    return {
        ...source.api.listings(rootPath),
        search: (options) => source.api.search({ ...options, rootPath })
    };
};

const createBoundedListingTaskObserver =
    (source: FileBrowserSource): FileBrowserTaskObserver =>
    async (taskId, signal) => {
        await withAbortableTimeout((deadlineSignal) => runWithAbortSignalScope([deadlineSignal, signal], (scopedSignal) => source.awaitTask(taskId, scopedSignal)), { timeoutMs: TIMEOUTS.API_REQUEST, timeoutMessage: 'Directory indexing exceeded its deadline' });
    };

const validateDirectoryLocation = async (source: FileBrowserSource, rootPath: string, path: string, signal: AbortSignal): Promise<void> => {
    const absolutePath = resolveAbsolutePath(rootPath, path);
    if (absolutePath === null) throw new Error('Selected directory has no absolute location.');
    if (source.type === 'host') {
        const located = await raceWithAbortSignal(source.api.locate(absolutePath, { signal }), signal);
        if (!isSameFilesystemLocation(rootPath, located.rootPath) || toVirtualPath(located.path) !== path || !isSameFilesystemLocation(absolutePath, located.absolutePath)) throw new Error('Host directory validation returned an inconsistent location.');
        return;
    }
    const listed = await raceWithAbortSignal(source.api.list({ path, limit: 1, signal }), signal);
    if (!isSameFilesystemLocation(rootPath, listed.workspacePathResolved) || toVirtualPath(listed.path) !== path) throw new Error('Workspace directory validation returned an inconsistent location.');
};

const settleUnconfirmedRelease: DirectoryListingReleaseRecovery = (_recover, settle) => {
    settle();
    return () => undefined;
};

class DirectoryBrowserListings {
    readonly #options: DirectoryBrowserListingsOptions;
    readonly #retirements = new Set<Promise<void>>();
    #sort: SortState<FileExplorerSortColumn>;
    #committed: DirectoryBrowserListing | null = null;
    #candidate: DirectoryBrowserListing | null = null;

    constructor(options: DirectoryBrowserListingsOptions) {
        this.#options = options;
        this.#sort = options.initialSort;
    }

    get committed(): DirectoryBrowserListing | null {
        return this.#committed;
    }

    get sort(): SortState<FileExplorerSortColumn> {
        return this.#sort;
    }

    set sort(sort: SortState<FileExplorerSortColumn>) {
        this.#sort = sort;
    }

    retireCandidate(): void {
        const candidate = this.#candidate;
        this.#candidate = null;
        if (candidate) this.#retire(candidate);
    }

    async open(target: DirectoryBrowserPendingTarget, isCurrent: () => boolean): Promise<DirectoryBrowserOpenOutcome> {
        this.retireCandidate();
        const listing = this.#createListing(target.rootPath);
        this.#candidate = listing;
        let failure: Error | null = null;
        let accepted = false;
        try {
            accepted = await listing.controller.navigate(target.path);
        } catch (error) {
            failure = ensureError(error);
        }
        if (this.#candidate !== listing) return { type: 'superseded' };
        this.#candidate = null;
        if (!isCurrent()) {
            this.#retire(listing);
            return { type: 'superseded' };
        }
        const resolvedRoot = listing.controller.getState().workspacePathResolved;
        if (!accepted || !resolvedRoot || (target.rootPath !== null && !isSameFilesystemLocation(target.rootPath, resolvedRoot))) {
            this.#retire(listing);
            return { type: 'failed', failure: failure ?? listing.failure ?? new Error('Directory listing could not establish its location.') };
        }
        listing.rootPath = resolvedRoot;
        const previous = this.#committed;
        this.#committed = listing;
        if (previous) this.#retire(previous);
        if (listing.sort.column !== this.#sort.column || listing.sort.direction !== this.#sort.direction) void listing.controller.setSort(this.#sort.column, this.#sort.direction).catch((error) => this.#options.onError(ensureError(error)));
        return { type: 'committed' };
    }

    destroy(): Promise<void> {
        this.retireCandidate();
        const committed = this.#committed;
        this.#committed = null;
        if (committed) this.#retire(committed);
        return Promise.allSettled([...this.#retirements]).then(() => undefined);
    }

    #createListing(rootPath: string | null): DirectoryBrowserListing {
        const { source, errorResolver, listingIdFactory, onCommittedState, onError } = this.#options;
        const sort = this.#sort;
        const listing: DirectoryBrowserListing = {
            rootPath,
            sort,
            failure: null,
            controller: new DirectoryListingController({
                api: createDirectoryBrowserListingApi(source, rootPath),
                awaitTask: createBoundedListingTaskObserver(source),
                subscribeReleaseRecovery: settleUnconfirmedRelease,
                errorResolver,
                entryType: 'directory',
                initialSort: sort,
                ...(listingIdFactory ? { listingIdFactory } : {}),
                onError: (error) => {
                    if (listing === this.#committed) onError(error);
                    else listing.failure = error;
                },
                onStateChange: (state) => {
                    if (listing !== this.#committed) return;
                    const rootChanged = source.type === 'workspace' && !state.isLoading && state.freshness === 'current' && state.errorMessage === null && state.workspacePathResolved !== null && listing.rootPath !== state.workspacePathResolved;
                    if (rootChanged) listing.rootPath = state.workspacePathResolved;
                    onCommittedState(rootChanged);
                }
            })
        };
        return listing;
    }

    #retire(listing: DirectoryBrowserListing): void {
        const retirement: Promise<void> = listing.controller
            .destroy()
            .catch((error) => this.#options.onError(ensureError(error)))
            .finally(() => this.#retirements.delete(retirement));
        this.#retirements.add(retirement);
    }
}

export { DirectoryBrowserListings, validateDirectoryLocation };
export type { DirectoryBrowserListing, DirectoryBrowserListingsOptions, DirectoryBrowserOpenOutcome };
