/* SoAI - Shared content preview media information helpers [frontend/assets/ts/core/ui/modals/contentpreview/mediaInfo.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { ensureError } from '@core/errors/coerce.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { resolvePathExtension } from '@core/filePathResolution.ts';
import { resolveFileMimeType } from '@core/media/mimeTypes.ts';
import { resolveHttpUrl } from '@core/security/public.ts';
import { i18n } from '@core/i18n/index.ts';
import { formatBytes } from '@core/primitives/byteSize.ts';
import { appendContentPreviewSourceReferenceMetric } from '@core/ui/modals/contentpreview/sourceReference.ts';
import type { ContentPreviewImageMetadata, ContentPreviewSourceReference } from '@core/ui/modals/contentpreview/types.ts';

type ContentPreviewMediaInfoItem = Readonly<{ value: HTMLElement }>;

type ContentPreviewMediaInfoClasses = Readonly<{
    info: string;
    item: string;
    label: string;
    value: string;
}>;

const CONTENT_PREVIEW_MEDIA_INFO_CLASSES: ContentPreviewMediaInfoClasses = Object.freeze({
    info: 'content-preview-media-info',
    item: 'content-preview-media-info-item',
    label: 'content-preview-media-info-label',
    value: 'content-preview-media-info-value'
});

const createContentPreviewMediaInfoHost = (documentRef: Document): HTMLDListElement => {
    const info = documentRef.createElement('dl');
    info.className = `${CONTENT_PREVIEW_MEDIA_INFO_CLASSES.info} glass-surface-light glass-surface--rounded`;
    return info;
};

const createContentPreviewMediaInfoItem = (documentRef: Document, host: HTMLDListElement, label: string): ContentPreviewMediaInfoItem => {
    const item = documentRef.createElement('div');
    item.className = CONTENT_PREVIEW_MEDIA_INFO_CLASSES.item;

    const title = documentRef.createElement('dt');
    title.className = CONTENT_PREVIEW_MEDIA_INFO_CLASSES.label;
    title.textContent = label;

    const value = documentRef.createElement('dd');
    value.className = CONTENT_PREVIEW_MEDIA_INFO_CLASSES.value;
    value.dir = 'auto';
    value.textContent = i18n.t('common.unknown');

    item.appendChild(title);
    item.appendChild(value);
    host.appendChild(item);

    return Object.freeze({ value });
};

const appendContentPreviewMediaSourceReference = (documentRef: Document, host: HTMLDListElement, sourceReference: ContentPreviewSourceReference | null): void => {
    appendContentPreviewSourceReferenceMetric(documentRef, host, sourceReference, {
        item: CONTENT_PREVIEW_MEDIA_INFO_CLASSES.item,
        label: CONTENT_PREVIEW_MEDIA_INFO_CLASSES.label,
        value: CONTENT_PREVIEW_MEDIA_INFO_CLASSES.value
    });
};

const resolveMediaUrlExtension = (value: string, baseUrl: string): string | null => {
    if (/^\s*(?:blob|data):/i.test(value)) return null;
    const resolved = resolveHttpUrl(value, baseUrl);
    if (!resolved) return null;
    const pathname = new URL(resolved).pathname;
    const leaf = pathname.slice(pathname.lastIndexOf('/') + 1);
    try {
        return resolvePathExtension(decodeURIComponent(leaf));
    } catch (error) {
        errorHandler.debug('ContentPreviewMediaInfo', 'Invalid URL filename encoding', ensureError(error));
        return null;
    }
};

const resolveContentPreviewMediaFormatLabel = ({ contentType, sourceReference, sourceUrl, title, documentRef }: Readonly<{ contentType: string | null; sourceReference: ContentPreviewSourceReference | null; sourceUrl: string; title: string; documentRef: Document }>): string => {
    const sourceExtension = sourceReference ? (sourceReference.type === 'url' ? resolveMediaUrlExtension(sourceReference.value, documentRef.baseURI) : resolvePathExtension(sourceReference.value)) : null;
    return (
        resolveFileMimeType({
            contentTypes: [contentType],
            extensions: [sourceExtension, resolveMediaUrlExtension(sourceUrl, documentRef.baseURI), resolvePathExtension(title)]
        }) ?? i18n.t('common.unknown')
    );
};

const formatContentPreviewMediaDuration = (durationSeconds: number): string => {
    if (!Number.isFinite(durationSeconds) || durationSeconds < 0) {
        return i18n.t('common.unknown');
    }
    const rounded = Math.round(durationSeconds);
    const hours = Math.floor(rounded / 3600);
    const minutes = Math.floor((rounded % 3600) / 60);
    const seconds = rounded % 60;
    if (hours > 0) {
        return `${hours}:${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}`;
    }
    return `${minutes}:${String(seconds).padStart(2, '0')}`;
};

const createContentPreviewMediaInfo = (inputArguments: { documentRef: Document; sourceReference: ContentPreviewSourceReference | null; metadata: ContentPreviewImageMetadata | null; sourceUrl: string; title: string; includeResolution: boolean }): Readonly<{ info: HTMLDListElement; resolution: ContentPreviewMediaInfoItem | null; duration: ContentPreviewMediaInfoItem }> => {
    const info = createContentPreviewMediaInfoHost(inputArguments.documentRef);
    appendContentPreviewMediaSourceReference(inputArguments.documentRef, info, inputArguments.sourceReference);
    const resolution = inputArguments.includeResolution ? createContentPreviewMediaInfoItem(inputArguments.documentRef, info, i18n.t('contentPreview.mediaInfo.resolution')) : null;
    const format = createContentPreviewMediaInfoItem(inputArguments.documentRef, info, i18n.t('contentPreview.mediaInfo.format'));
    const size = createContentPreviewMediaInfoItem(inputArguments.documentRef, info, i18n.t('contentPreview.mediaInfo.size'));
    const duration = createContentPreviewMediaInfoItem(inputArguments.documentRef, info, i18n.t('contentPreview.mediaInfo.duration'));

    format.value.textContent = resolveContentPreviewMediaFormatLabel({ contentType: inputArguments.metadata?.contentType ?? null, sourceReference: inputArguments.sourceReference, sourceUrl: inputArguments.sourceUrl, title: inputArguments.title, documentRef: inputArguments.documentRef });
    size.value.textContent = formatBytes(inputArguments.metadata?.contentLength ?? null);

    return Object.freeze({ info, resolution, duration });
};

export { resolveContentPreviewMediaFormatLabel, createContentPreviewMediaInfo, formatContentPreviewMediaDuration };
