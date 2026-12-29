/* SoAI - Shared API authenticated download [frontend/assets/ts/core/api/authenticatedDownload.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { BufferedApiResponse } from '@core/api/bufferedResponse.ts';
import { downloadBlob, sanitizeDownloadFilename } from '@core/primitives/download.ts';
import { throwIfAborted } from '@core/errors/abort.ts';
import { resolvePathExtension } from '@core/filePathResolution.ts';
import { toTrimmedString } from '@core/normalize.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';

const parseContentDispositionFilename = (headerValue: string | null): string | null => {
    const header = toTrimmedString(headerValue);
    if (!header) {
        return null;
    }
    const utf8Match = header.match(/filename\*=UTF-8''([^;]+)/i);
    if (utf8Match?.[1]) {
        try {
            return decodeURIComponent(utf8Match[1]);
        } catch (error) {
            const runtimeError = ensureError(error);
            errorHandler.debug('AuthenticatedDownload', 'Failed to decode UTF-8 filename from content-disposition header', runtimeError);
            return utf8Match[1];
        }
    }
    const quotedMatch = header.match(/filename=\"([^\"]+)\"/i);
    if (quotedMatch?.[1]) {
        return quotedMatch[1];
    }
    const plainMatch = header.match(/filename=([^;]+)/i);
    if (plainMatch?.[1]) {
        return plainMatch[1].trim();
    }
    return null;
};

const downloadAuthenticatedResponse = async <ResponseValue>(responseValue: ResponseValue, options: { filename?: string | null; filenameStem?: string; requireFilename?: boolean; signal?: AbortSignal | undefined } = {}): Promise<string> => {
    throwIfAborted(options.signal);
    let blob: Blob;
    let headers: Headers;
    if (responseValue instanceof BufferedApiResponse) {
        blob = responseValue.body;
        headers = responseValue.headers;
    } else if (typeof Response === 'function' && responseValue instanceof Response) {
        blob = await responseValue.blob();
        headers = responseValue.headers;
    } else {
        throw new Error('Authenticated download requires a response object');
    }
    const headerFilename = parseContentDispositionFilename(headers.get('content-disposition'));
    const fallbackFilename = typeof options.filename === 'string' ? toTrimmedString(options.filename) : '';
    const extension = options.filenameStem === undefined ? null : resolvePathExtension(headerFilename);
    const filenameCandidate = extension === null ? headerFilename || fallbackFilename : `${options.filenameStem}.${extension}`;
    const filename = filenameCandidate ? sanitizeDownloadFilename(filenameCandidate, options.requireFilename === true ? '' : 'download') : '';
    if (options.requireFilename === true && filename === '') return '';
    throwIfAborted(options.signal);
    downloadBlob(blob, filename);
    return filename || '';
};

export { downloadAuthenticatedResponse };
