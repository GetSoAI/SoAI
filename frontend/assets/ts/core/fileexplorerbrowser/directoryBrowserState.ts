/* SoAI - Directory browser state projection and confirmation eligibility [frontend/assets/ts/core/fileexplorerbrowser/directoryBrowserState.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { createInitialDirectoryListingState } from '@core/fileexplorerbrowser/directoryListingContracts.ts';
import { sortFileExplorerEntries, type FileExplorerSortColumn } from '@core/fileexplorerbrowser/entrySorting.ts';
import type { DirectoryBrowserActivity, DirectoryBrowserPendingTarget, DirectoryBrowserState, DirectoryListingBrowserState } from '@core/fileexplorerbrowser/types.ts';
import type { SortState } from '@core/ui/tables/sortableTable.ts';

interface DirectoryBrowserProjectionInput {
    readonly listing: DirectoryListingBrowserState | null;
    readonly rootPath: string | null;
    readonly sort: SortState<FileExplorerSortColumn>;
    readonly activity: DirectoryBrowserActivity;
    readonly pendingTarget: DirectoryBrowserPendingTarget | null;
    readonly pendingQuery: string | null;
    readonly intentError: string | null;
    readonly intentRevision: number;
    readonly locationRevision: number;
    readonly rootPaths: readonly string[];
}

const projectDirectoryBrowserState = (input: DirectoryBrowserProjectionInput): DirectoryBrowserState => {
    const listing = input.listing ?? createInitialDirectoryListingState();
    const committed = input.listing !== null;
    const searchPending = input.pendingQuery !== null;
    const isLoading = listing.isLoading || searchPending || (!committed && input.activity !== 'idle');
    const errorMessage = input.intentError ?? (searchPending ? null : listing.errorMessage);
    return {
        ...listing,
        workspacePathResolved: input.rootPath,
        query: input.pendingQuery ?? listing.query,
        entries: isLoading ? [] : listing.query ? sortFileExplorerEntries(listing.entries, input.sort.column, input.sort.direction) : listing.entries,
        isLoading,
        errorMessage,
        activity: input.activity,
        pendingTarget: input.pendingTarget,
        intentRevision: input.intentRevision,
        locationRevision: input.locationRevision,
        initialized: committed && input.activity !== 'initializing',
        rootPaths: input.rootPaths,
        pendingRootPath: input.pendingTarget?.rootPath ?? null,
        canConfirm: committed && input.activity === 'idle' && !isLoading && errorMessage === null && listing.freshness === 'current'
    };
};

export { projectDirectoryBrowserState };
export type { DirectoryBrowserProjectionInput };
