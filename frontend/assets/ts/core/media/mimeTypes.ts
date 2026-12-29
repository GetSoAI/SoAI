/* SoAI - Shared MIME type predicates [frontend/assets/ts/core/media/mimeTypes.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { toTrimmedString } from '@core/normalize.ts';

const isImageMimeType = (value: string): boolean => value.startsWith('image/');

const normalizeMimeType = (value: string | null | undefined): string => toTrimmedString(value).split(';', 1)[0]?.trim().toLowerCase() ?? '';

const isGenericBinaryMimeType = (value: string): boolean => value === 'application/octet-stream' || value === 'binary/octet-stream';

const resolveMimeTypeGuessFromExtension = (extension: string): string | null => {
    const normalized = extension.trim().toLowerCase();
    if (!normalized) {
        return null;
    }
    if (normalized === 'jpg' || normalized === 'jpeg') return 'image/jpeg';
    if (normalized === 'png') return 'image/png';
    if (normalized === 'gif') return 'image/gif';
    if (normalized === 'webp') return 'image/webp';
    if (normalized === 'bmp') return 'image/bmp';
    if (normalized === 'heic') return 'image/heic';
    if (normalized === 'heif') return 'image/heif';
    if (normalized === 'svg') return 'image/svg+xml';
    if (normalized === 'avif') return 'image/avif';
    if (normalized === 'apng') return 'image/apng';
    if (normalized === 'ico') return 'image/vnd.microsoft.icon';
    if (normalized === 'tif' || normalized === 'tiff') return 'image/tiff';
    if (normalized === 'pdf') return 'application/pdf';
    if (normalized === 'txt') return 'text/plain';
    if (normalized === 'md' || normalized === 'markdown') return 'text/markdown';
    if (normalized === 'csv') return 'text/csv';
    if (normalized === 'json') return 'application/json';
    if (normalized === 'xml') return 'application/xml';
    if (normalized === 'mp3') return 'audio/mpeg';
    if (normalized === 'wav') return 'audio/wav';
    if (normalized === 'ogg') return 'audio/ogg';
    if (normalized === 'm4a') return 'audio/mp4';
    if (normalized === 'flac') return 'audio/flac';
    if (normalized === 'aac') return 'audio/aac';
    if (normalized === 'opus' || normalized === 'oga') return 'audio/ogg';
    if (normalized === 'weba') return 'audio/webm';
    if (normalized === 'aif' || normalized === 'aiff') return 'audio/aiff';
    if (normalized === 'mp4') return 'video/mp4';
    if (normalized === 'webm') return 'video/webm';
    if (normalized === 'mov') return 'video/quicktime';
    if (normalized === 'mkv') return 'video/x-matroska';
    if (normalized === 'm4v') return 'video/mp4';
    if (normalized === 'ogv') return 'video/ogg';
    if (normalized === 'mpg' || normalized === 'mpeg') return 'video/mpeg';
    return null;
};

const resolveFileMimeType = ({ contentTypes, extensions = [] }: Readonly<{ contentTypes: readonly (string | null)[]; extensions?: readonly (string | null)[] }>): string | null => {
    let genericType: string | null = null;
    for (const candidate of contentTypes) {
        const normalized = normalizeMimeType(candidate);
        if (!normalized) continue;
        if (!isGenericBinaryMimeType(normalized)) return normalized;
        genericType ??= normalized;
    }
    for (const extension of extensions) {
        const guessed = extension ? resolveMimeTypeGuessFromExtension(extension) : null;
        if (guessed) return guessed;
    }
    return genericType;
};

export { isImageMimeType, normalizeMimeType, resolveMimeTypeGuessFromExtension, resolveFileMimeType };
