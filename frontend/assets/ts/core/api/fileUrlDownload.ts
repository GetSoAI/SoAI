/* SoAI - Verified file URL download [frontend/assets/ts/core/api/fileUrlDownload.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { downloadAuthenticatedResponse } from '@core/api/authenticatedDownload.ts';
import { decodeBufferedFileResponse } from '@core/api/contracts/downloadContracts.ts';
import { buildMediaProxyUrl } from '@core/api/endpoints/webuiPreviewPaths.ts';
import { FILE_TRANSFER_REQUEST_TIMEOUT_MS } from '@core/api/fileTransferTimeout.ts';
import { getApiClient } from '@core/api/service.ts';
import { getLocation } from '@core/environment/public.ts';
import { throwIfAborted } from '@core/errors/abort.ts';
import { triggerDownloadLink } from '@core/primitives/download.ts';

interface FileUrlDownloadOptions {
    filename?: string | null;
    signal?: AbortSignal | null | undefined;
}

const downloadFileUrl = async (url: string, options: FileUrlDownloadOptions = {}): Promise<void> => {
    const signal = options.signal ?? undefined;
    const filename = options.filename ?? '';
    throwIfAborted(signal);
    const location = getLocation();
    const target = new URL(url, location.href);
    if (target.protocol === 'data:' || target.protocol === 'blob:') {
        triggerDownloadLink({ href: url, filename, forceDownload: true });
        return;
    }
    const endpoint = target.origin === location.origin ? `${target.pathname}${target.search}` : buildMediaProxyUrl(target.href, true);
    const response = await getApiClient().get(endpoint, { cache: 'no-store', rawResponse: true, bufferRawResponse: true, timeoutMs: FILE_TRANSFER_REQUEST_TIMEOUT_MS, signal });
    await downloadAuthenticatedResponse(decodeBufferedFileResponse(response), { filename, signal });
};

export { downloadFileUrl };
