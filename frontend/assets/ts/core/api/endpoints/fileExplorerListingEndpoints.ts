/* SoAI - Shared frontend API endpoint layer file explorer listing endpoints [frontend/assets/ts/core/api/endpoints/fileExplorerListingEndpoints.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { decodeFileExplorerListingAcceptedResponse, decodeFileExplorerListingLocateResponse, decodeFileExplorerListingPageResponse, decodeFileExplorerListingReleasedResponse, serializeFileExplorerListingLocateQuery, serializeFileExplorerListingPageQuery, serializeFileExplorerListingStartRequest } from '@core/api/contracts/fileExplorerListingContracts.ts';
import type { DirectoryListingTransport, FileExplorerListingAcceptedResponse, FileExplorerListingLocateOptions, FileExplorerListingLocateResponse, FileExplorerListingPageOptions, FileExplorerListingPageResponse, FileExplorerListingReleasedResponse } from '@core/api/contracts/fileExplorerListingContractTypes.ts';
import { FILE_EXPLORER_BASE_PATH } from '@core/api/endpoints/fileExplorerPaths.ts';
import type { ApiClientContext } from '@core/api/types/apiClientContext.ts';
import { buildSignalRequestOptions, requireNonBlankRequestString } from '@core/api/requestOptions.ts';

const HOST_FILESYSTEM_BROWSER_BASE_PATH = '/api/v1/webui/users/workspace-browser';
const LISTING_ID_PATTERN = /^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$/;

const requireListingIdentity = <Response extends { listingId: string }>(response: Response, listingId: string): Response => {
    if (response.listingId !== listingId) throw new TypeError('File explorer response has an unexpected listing identity');
    return response;
};

const createListingEndpoints = (api: ApiClientContext, basePath: string, rootPath: string | null): DirectoryListingTransport => {
    const rootQuery = rootPath === null ? {} : { 'root_path': rootPath };
    const requireValue = (value: string, field: string): string => requireNonBlankRequestString(value, field, 'fileExplorer');
    const requireListingId = (value: string, field: string): string => {
        const listingId = requireValue(value, field);
        if (!LISTING_ID_PATTERN.test(listingId)) throw new TypeError(`fileExplorer ${field} is invalid`);
        return listingId;
    };
    return {
        startListing: async (listingId: string, path: string, signal?: AbortSignal): Promise<FileExplorerListingAcceptedResponse> => {
            const validatedListingId = requireListingId(listingId, 'startListing.listingId');
            return requireListingIdentity(decodeFileExplorerListingAcceptedResponse(await api.post(`${basePath}/listings`, { ...serializeFileExplorerListingStartRequest(validatedListingId, requireValue(path, 'startListing.path')), ...rootQuery }, signal ? { signal } : undefined)), validatedListingId);
        },
        getListingPage: async (listingId: string, options: FileExplorerListingPageOptions): Promise<FileExplorerListingPageResponse> => {
            const validatedListingId = requireListingId(listingId, 'getListingPage.listingId');
            const response = requireListingIdentity(
                decodeFileExplorerListingPageResponse(
                    await api.get(`${basePath}/listings/${api.encodePathSegment(validatedListingId)}`, {
                        ...buildSignalRequestOptions(options),
                        query: { ...serializeFileExplorerListingPageQuery(options), ...rootQuery }
                    })
                ),
                validatedListingId
            );
            if (response.offset !== options.offset || response.limit !== options.limit) {
                throw new TypeError('File explorer response has unexpected pagination coordinates');
            }
            return response;
        },
        locateListingEntry: async (listingId: string, name: string, options: FileExplorerListingLocateOptions): Promise<FileExplorerListingLocateResponse> =>
            decodeFileExplorerListingLocateResponse(
                await api.get(`${basePath}/listings/${api.encodePathSegment(requireListingId(listingId, 'locateListingEntry.listingId'))}/locate`, {
                    ...buildSignalRequestOptions(options),
                    query: { ...serializeFileExplorerListingLocateQuery(requireValue(name, 'locateListingEntry.name'), options), ...rootQuery }
                })
            ),
        releaseListing: async (listingId: string, signal?: AbortSignal): Promise<FileExplorerListingReleasedResponse> => {
            const validatedListingId = requireListingId(listingId, 'releaseListing.listingId');
            return requireListingIdentity(decodeFileExplorerListingReleasedResponse(await api.delete(`${basePath}/listings/${api.encodePathSegment(validatedListingId)}`, signal ? { keepalive: true, signal } : { keepalive: true })), validatedListingId);
        }
    };
};

const createFileExplorerListingEndpoints = (api: ApiClientContext): DirectoryListingTransport => createListingEndpoints(api, FILE_EXPLORER_BASE_PATH, null);

const createHostFilesystemListingEndpoints = (api: ApiClientContext, rootPath: string): DirectoryListingTransport => createListingEndpoints(api, HOST_FILESYSTEM_BROWSER_BASE_PATH, requireNonBlankRequestString(rootPath, 'listings.rootPath', 'workspaceBrowser'));

export { createFileExplorerListingEndpoints, createHostFilesystemListingEndpoints };
