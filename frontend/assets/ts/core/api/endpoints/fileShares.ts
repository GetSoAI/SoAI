/* SoAI - Authenticated original-file sharing [frontend/assets/ts/core/api/endpoints/fileShares.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { buildMediaProxyUrl } from '@core/api/endpoints/webuiPreviewPaths.ts';
import { isAbsoluteHttpUrl } from '@core/security/public.ts';
import type { ApiClientContext } from '@core/api/types/apiClientContext.ts';
import { decodeSoaiToken, type SoaiPathTokenResponse } from '@core/api/contracts/webuiChatOperationContracts.ts';
import { serializeFileShareRequest } from '@core/api/contracts/fileShareContracts.ts';
import { decodeBase64Bytes } from '@core/primitives/base64.ts';
import type { ContentPreviewShareSource } from '@core/ui/modals/contentpreview/types.ts';
import { fetchSystemLimits } from '@core/api/systemLimitsService.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { createUploadSizeError } from '@core/errors/uploadSizeError.ts';
import { throwIfAborted } from '@core/errors/abort.ts';

const readOriginalDownload = async (api: ApiClientContext, url: string, maximumBytes: number, signal?: AbortSignal): Promise<Blob> => {
    if (!url.startsWith('/api/') && !isAbsoluteHttpUrl(url)) throw new Error('File sharing requires a valid original download');
    const endpoint = url.startsWith('/api/') ? url : buildMediaProxyUrl(url, true);
    const response = await api.get(endpoint, { rawResponse: true, signal });
    if (!(response instanceof Response) || !response.ok || response.body === null) throw new Error('The original file is unavailable');
    const reader = response.body.getReader();
    const chunks: Uint8Array<ArrayBuffer>[] = [];
    let total = 0;
    let finished = false;
    try {
        while (true) {
            throwIfAborted(signal);
            const next = await reader.read();
            if (next.done) {
                finished = true;
                break;
            }
            total += next.value.length;
            if (total > maximumBytes) throw createUploadSizeError(maximumBytes);
            chunks.push(Uint8Array.from(next.value));
        }
    } finally {
        try {
            if (!finished) await reader.cancel().catch((error) => errorHandler.debug('FileSharing', 'Original file reader cancellation failed', ensureError(error)));
        } finally {
            reader.releaseLock();
        }
    }
    return new Blob(chunks, { type: response.headers.get('Content-Type') ?? 'application/octet-stream' });
};

type FileSharePreparer = (source: ContentPreviewShareSource, signal?: AbortSignal) => Promise<string>;

const createFileSharePreparer =
    (api: ApiClientContext): FileSharePreparer =>
    async (source, signal) => {
        let result: SoaiPathTokenResponse;
        if (source.type === 'attachment' || source.type === 'workspace' || source.type === 'tool' || source.type === 'studio') {
            result = decodeSoaiToken(await api.post('/api/v1/webui/file-shares', serializeFileShareRequest(source), { signal }));
        } else {
            const maximumBytes = (await fetchSystemLimits({ fresh: true })).maxFileUploadBytes;
            throwIfAborted(signal);
            let file: Blob;
            if (source.type === 'download') {
                file = await readOriginalDownload(api, source.url, maximumBytes, signal);
            } else {
                const match = /^data:([^;,]+);base64,([A-Za-z0-9+/=\s]+)$/.exec(source.url);
                if (!match) throw new Error('An inline file requires its original encoded bytes');
                const encoded = (match[2] ?? '').replace(/\s/g, '');
                if ((encoded.length * 3) / 4 - (encoded.endsWith('==') ? 2 : encoded.endsWith('=') ? 1 : 0) > maximumBytes) throw createUploadSizeError(maximumBytes);
                file = new Blob([Uint8Array.from(decodeBase64Bytes(encoded))], { type: match[1] ?? 'application/octet-stream' });
            }
            throwIfAborted(signal);
            const form = new FormData();
            form.append('file', file, source.filename);
            result = decodeSoaiToken(await api.post('/api/v1/webui/file-shares', form, { signal, headers: {} }));
        }
        if (result.state !== 'available') throw new Error('The original file is unavailable');
        return result.token;
    };

export { createFileSharePreparer };
export type { FileSharePreparer };
