/* SoAI - File Explorer path download [frontend/assets/ts/core/fileexplorerbrowser/pathDownload.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { downloadAuthenticatedResponse } from '@core/api/authenticatedDownload.ts';
import type { ApiClient } from '@core/api/service.ts';
import { buildFileExplorerDownloadUrl } from '@core/api/endpoints/fileExplorerPaths.ts';
import { getConnectionState } from '@core/connectionstate/service.ts';
import { getLocation, getWindow } from '@core/environment/public.ts';
import { throwIfAborted } from '@core/errors/abort.ts';
import { basenameVirtualPath } from '@core/fileexplorerbrowser/paths.ts';
import { sanitizeDownloadFilename, triggerDownloadLink } from '@core/primitives/download.ts';

type FileExplorerDownloadFiles = Pick<ApiClient['fileExplorer'], 'download' | 'metadata'>;

const CONNECT_DOWNLOAD_CHANNEL = 'soaiConnectDownloads';

interface FileExplorerPathDownloadOptions {
    signal?: AbortSignal | undefined;
    isCurrent?: () => boolean;
}

const isApiAtPageRoot = (): boolean => {
    const baseUrl = getConnectionState().getBaseUrl();
    const { origin } = getLocation();
    return baseUrl !== null && new URL(baseUrl, origin).href === new URL(origin).href;
};

const doesConnectReadLinksInPage = (): boolean => CONNECT_DOWNLOAD_CHANNEL in getWindow();

const downloadFileExplorerPath = async (files: FileExplorerDownloadFiles, path: string, { signal, isCurrent = () => true }: FileExplorerPathDownloadOptions = {}): Promise<void> => {
    const requestOptions = signal === undefined ? {} : { signal };
    const filename = basenameVirtualPath(path);
    const { isDirectory } = await files.metadata(path, requestOptions);
    throwIfAborted(signal);
    if (!isCurrent()) return;
    if (!isDirectory && isApiAtPageRoot() && !doesConnectReadLinksInPage()) {
        triggerDownloadLink({ href: buildFileExplorerDownloadUrl(path), filename: sanitizeDownloadFilename(filename, 'download') });
        return;
    }
    const response = await files.download(path, requestOptions);
    if (isCurrent()) await downloadAuthenticatedResponse(response, { filename, signal });
};

export { downloadFileExplorerPath };
export type { FileExplorerDownloadFiles };
