/* SoAI - File explorer page control layer content preview media controller [frontend/assets/ts/pages/fileexplorer/controllers/fileExplorerContentPreviewMediaController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isFileBrowserImagePreviewMimeType } from '@core/fileexplorerbrowser/mediaClassification.ts';
import { identifyStaticRasterImage, type StaticRasterImage } from '@core/media/staticRasterImage.ts';
import { normalizeMimeType, resolveFileMimeType } from '@core/media/mimeTypes.ts';
import { raceWithAbortSignal, throwIfAborted } from '@core/errors/abort.ts';
import type { ContentPreviewImageMetadata } from '@core/ui/modals/contentpreview/types.ts';
import type { FileBrowserMetadata } from '@core/fileexplorerbrowser/types.ts';
import type { BufferedApiResponse } from '@core/api/bufferedResponse.ts';

type FileExplorerContentPreviewMediaHost = Readonly<{
    downloadResponse: (path: string, signal?: AbortSignal) => Promise<BufferedApiResponse>;
}>;

type FileExplorerContentPreviewMediaType = 'audio' | 'image' | 'video';

type FileExplorerContentPreviewMedia = Readonly<{
    sourceUrl: string;
    imageMetadata: ContentPreviewImageMetadata | null;
    staticImage?: StaticRasterImage;
}>;

const createFileExplorerContentPreviewMedia = async (host: FileExplorerContentPreviewMediaHost, metadata: Pick<FileBrowserMetadata, 'path' | 'mimeType'>, signal?: AbortSignal): Promise<FileExplorerContentPreviewMedia> => {
    throwIfAborted(signal);
    const request = host.downloadResponse(metadata.path, signal);
    const response = signal ? await raceWithAbortSignal(request, signal) : await request;
    throwIfAborted(signal);
    const contentTypeHeader = response.headers.get('Content-Type');
    const contentLengthHeader = response.headers.get('Content-Length');
    const blob = response.body;
    const contentType = resolveFileMimeType({ contentTypes: [contentTypeHeader, blob.type, metadata.mimeType] });
    const contentLengthValue = contentLengthHeader ? Number(contentLengthHeader) : blob.size;
    const contentLength = Number.isFinite(contentLengthValue) && contentLengthValue >= 0 ? contentLengthValue : blob.size;
    const staticImage = isFileBrowserImagePreviewMimeType(metadata.mimeType) ? await identifyStaticRasterImage(blob, signal) : null;
    return Object.freeze({
        ...(staticImage ? { staticImage } : {}),
        sourceUrl: URL.createObjectURL(contentType && normalizeMimeType(blob.type) !== contentType ? blob.slice(0, blob.size, contentType) : blob),
        imageMetadata: Object.freeze({
            contentType,
            contentLength
        })
    });
};

const revokeFileExplorerContentPreviewMediaUrl = (url: string | null): void => {
    if (!url) {
        return;
    }
    URL.revokeObjectURL(url);
};

export { createFileExplorerContentPreviewMedia, revokeFileExplorerContentPreviewMediaUrl };
export type { FileExplorerContentPreviewMedia, FileExplorerContentPreviewMediaHost, FileExplorerContentPreviewMediaType };
