/* SoAI - Shared file explorer browser media classification [frontend/assets/ts/core/fileexplorerbrowser/mediaClassification.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { normalizeMimeType } from '@core/media/mimeTypes.ts';
import type { FileBrowserMediaType } from '@core/fileexplorerbrowser/types.ts';

const isFileBrowserImagePreviewMimeType = (mimeType: string): boolean => {
    return normalizeMimeType(mimeType).startsWith('image/');
};

const isFileBrowserAudioPreviewMimeType = (mimeType: string): boolean => {
    return normalizeMimeType(mimeType).startsWith('audio/');
};

const isFileBrowserTextPreviewMimeType = (mimeType: string): boolean => {
    const normalized = normalizeMimeType(mimeType);
    if (!normalized) {
        return false;
    }
    if (normalized.startsWith('text/')) {
        return true;
    }
    return normalized === 'application/javascript' || normalized === 'application/ecmascript' || normalized === 'application/sql' || normalized === 'application/graphql' || normalized === 'application/json' || normalized === 'application/xml' || normalized === 'application/xhtml+xml' || normalized.endsWith('+json') || normalized.endsWith('+xml') || normalized === 'application/x-yaml' || normalized === 'application/x-ndjson' || normalized === 'application/jsonl';
};

const isFileBrowserPdfPreviewMimeType = (mimeType: string): boolean => normalizeMimeType(mimeType) === 'application/pdf';

const classifyFileBrowserMimeType = (mimeType: string): FileBrowserMediaType => {
    const normalized = normalizeMimeType(mimeType);
    if (normalized.startsWith('image/') && normalized !== 'image/svg+xml') {
        return 'image';
    }
    if (normalized.startsWith('audio/')) {
        return 'audio';
    }
    if (normalized.startsWith('video/')) {
        return 'video';
    }
    if (isFileBrowserTextPreviewMimeType(normalized)) {
        return 'text';
    }
    if (isFileBrowserPdfPreviewMimeType(normalized) || normalized === 'application/msword' || normalized === 'application/rtf' || normalized === 'application/vnd.ms-excel' || normalized === 'application/vnd.ms-powerpoint') {
        return 'document';
    }
    if (normalized.startsWith('application/vnd.openxmlformats-officedocument.') || normalized.startsWith('application/vnd.oasis.opendocument.')) {
        return 'document';
    }
    return 'file';
};

export { classifyFileBrowserMimeType, isFileBrowserPdfPreviewMimeType, isFileBrowserAudioPreviewMimeType, isFileBrowserImagePreviewMimeType, isFileBrowserTextPreviewMimeType };
