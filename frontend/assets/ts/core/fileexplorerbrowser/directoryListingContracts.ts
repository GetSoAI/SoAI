/* SoAI - Directory snapshot transport contracts [frontend/assets/ts/core/fileexplorerbrowser/directoryListingContracts.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { DirectoryListingTransport, FileExplorerListingEntryType } from '@core/api/contracts/fileExplorerListingContractTypes.ts';
import type { DirectoryListingBrowserState, FileBrowserEntry } from '@core/fileexplorerbrowser/types.ts';
import type { FileExplorerSearchResponse } from '@core/api/contracts/fileExplorerContractTypes.ts';

type DirectoryListingReleaseRecovery = (recover: () => void, authEnded: () => void, failure: Error, listingId: string) => () => void;

interface DirectoryListingApi extends DirectoryListingTransport {
    search(options: { path: string; query: string; limit: number; includeTotal: boolean; entryType?: FileExplorerListingEntryType; signal: AbortSignal }): Promise<FileExplorerSearchResponse>;
}

interface DirectoryListingSnapshot {
    readonly updatedAtMs: number;
    readonly currentPath: string;
    readonly workspacePathResolved: string;
    readonly entries: readonly FileBrowserEntry[];
    readonly total: number;
    readonly hasMore: boolean;
    readonly nextOffset: number | null;
}

interface DirectoryListingSelection {
    readonly paths: readonly string[];
    readonly removeMissing: (paths: readonly string[]) => void;
}

const createInitialDirectoryListingState = (): DirectoryListingBrowserState => ({
    updatedAtMs: null,
    currentPath: '/',
    workspacePathResolved: null,
    query: '',
    entries: [],
    truncated: false,
    isLoading: false,
    errorMessage: null,
    sessionRevision: 0,
    total: 0,
    hasMore: false,
    nextOffset: null,
    isLoadingMore: false,
    freshness: 'current'
});

export { createInitialDirectoryListingState };
export type { DirectoryListingReleaseRecovery, DirectoryListingApi, DirectoryListingSnapshot, DirectoryListingSelection };
