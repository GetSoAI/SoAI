/* SoAI - Shared file explorer browser contracts [frontend/assets/ts/core/fileexplorerbrowser/types.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { FileExplorerPreviewResponse, FileExplorerListResponse, FileExplorerSearchResponse } from '@core/api/contracts/fileExplorerContractTypes.ts';
import type { DirectoryListingTransport, FileExplorerListingEntryType } from '@core/api/contracts/fileExplorerListingContractTypes.ts';
import type { HostFilesystemLocateResponse, HostFilesystemRootsResponse } from '@core/api/contracts/hostFilesystemBrowserContracts.ts';
import type { FileEntryTypeId } from '@core/fileexplorerbrowser/entryTypeMappings.ts';

interface FileBrowserListOptions {
    path?: string;
    offset?: number;
    limit?: number;
    signal?: AbortSignal;
}

interface FileBrowserSearchOptions {
    path?: string;
    query: string;
    offset?: number;
    limit?: number;
    caseSensitive?: boolean;
    includeTotal?: boolean;
    entryType?: FileExplorerListingEntryType;
    signal?: AbortSignal;
}

interface HostFileBrowserListOptions extends FileBrowserListOptions {
    rootPath?: string;
}

interface HostFileBrowserSearchOptions extends FileBrowserSearchOptions {
    rootPath?: string;
}

interface ReadOnlyFileBrowserApi extends DirectoryListingTransport {
    list(options?: FileBrowserListOptions): Promise<FileExplorerListResponse>;
    search(options: FileBrowserSearchOptions): Promise<FileExplorerSearchResponse>;
}

interface HostFilesystemBrowserApi {
    roots(options?: { signal?: AbortSignal }): Promise<HostFilesystemRootsResponse>;
    locate(path: string, options?: { signal?: AbortSignal }): Promise<HostFilesystemLocateResponse>;
    list(options: HostFileBrowserListOptions): Promise<FileExplorerListResponse>;
    search(options: HostFileBrowserSearchOptions): Promise<FileExplorerSearchResponse>;
    listings(rootPath: string): DirectoryListingTransport;
}

type FileBrowserTaskObserver = (taskId: string, signal: AbortSignal) => Promise<void>;

type FileBrowserSource = { type: 'workspace'; api: ReadOnlyFileBrowserApi; awaitTask: FileBrowserTaskObserver } | { type: 'host'; api: HostFilesystemBrowserApi; awaitTask: FileBrowserTaskObserver };

interface FileBrowserEntry {
    path: string;
    name: string;
    isDirectory: boolean;
    size: number;
    modifiedAt: string;
    modifiedAtTimestamp: number;
    mimeType: string;
    typeId: FileEntryTypeId;
    typeRank: number;
    permissions: string;
}

interface FileBrowserMetadata {
    path: string;
    name: string;
    isDirectory: boolean;
    size: number;
    modifiedAt: string;
    mimeType: string;
    typeId: FileEntryTypeId;
    typeRank: number;
    permissions: string;
    sha256: string | null;
}

type FileBrowserRecord = FileBrowserEntry | FileBrowserMetadata;

interface FileEntryIconDescriptor {
    name: string;
    mimeType?: string | null;
    isDirectory: boolean;
}

type FileBrowserReadPayload = FileExplorerPreviewResponse;

interface FileBrowserListPayload {
    path: string;
    entries: FileBrowserEntry[];
    total: number;
    offset: number;
    limit: number;
}

type FileBrowserMediaType = 'audio' | 'document' | 'file' | 'image' | 'text' | 'video';

interface FileBrowserState {
    currentPath: string;
    workspacePathResolved: string | null;
    query: string;
    entries: readonly FileBrowserEntry[];
    truncated: boolean;
    isLoading: boolean;
    errorMessage: string | null;
}

interface DirectoryListingBrowserState extends FileBrowserState {
    updatedAtMs: number | null;
    freshness: 'current' | 'refreshing' | 'stale' | 'unavailable';
    sessionRevision: number;
    total: number;
    hasMore: boolean;
    nextOffset: number | null;
    isLoadingMore: boolean;
}

type DirectoryBrowserActivity = 'idle' | 'initializing' | 'navigating' | 'searching' | 'refreshing' | 'validating';

interface DirectoryBrowserPendingTarget {
    rootPath: string | null;
    path: string;
}

interface DirectoryBrowserState extends DirectoryListingBrowserState {
    activity: DirectoryBrowserActivity;
    pendingTarget: DirectoryBrowserPendingTarget | null;
    intentRevision: number;
    locationRevision: number;
    initialized: boolean;
    rootPaths: readonly string[];
    pendingRootPath: string | null;
    canConfirm: boolean;
}

interface FileBrowserLoadResponse {
    currentPath: string;
    workspacePathResolved: string | null;
    query: string;
    entries: readonly FileBrowserEntry[];
    truncated: boolean;
}

interface FileBrowserErrorResolver {
    resolve(error: Error): string;
}

export type { DirectoryBrowserActivity, DirectoryBrowserPendingTarget, DirectoryBrowserState, DirectoryListingBrowserState, FileBrowserEntry, FileBrowserErrorResolver, FileBrowserListOptions, FileBrowserListPayload, FileBrowserLoadResponse, FileBrowserMediaType, FileBrowserMetadata, FileBrowserReadPayload, FileBrowserRecord, FileBrowserSearchOptions, FileBrowserSource, FileBrowserState, FileBrowserTaskObserver, FileEntryIconDescriptor, HostFileBrowserListOptions, HostFileBrowserSearchOptions, HostFilesystemBrowserApi, ReadOnlyFileBrowserApi };
