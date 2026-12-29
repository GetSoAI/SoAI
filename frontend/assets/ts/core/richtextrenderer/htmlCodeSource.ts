/* SoAI - HTML code source recognition [frontend/assets/ts/core/richtextrenderer/htmlCodeSource.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { normalizeMimeType } from '@core/media/mimeTypes.ts';

const resolveHtmlPreviewHint = (mimeType: string | null | undefined, truncated = false): 'html' | 'truncated' | undefined => {
    if (truncated) return 'truncated';
    const normalized = normalizeMimeType(mimeType);
    return normalized === 'text/html' || normalized === 'application/xhtml+xml' ? 'html' : undefined;
};

const isHtmlDocumentSource = (source: string): boolean => {
    let content = source.trimStart();
    while (content.startsWith('<!--')) {
        const end = content.indexOf('-->', 4);
        if (end < 0) return false;
        content = content.slice(end + 3).trimStart();
    }
    return /^(?:<!doctype\s+html(?=[\s>])|<html(?=[\s>]))/i.test(content);
};

export { isHtmlDocumentSource, resolveHtmlPreviewHint };
