/* SoAI - Typed upload size rejection and localized presentation [frontend/assets/ts/core/errors/uploadSizeError.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { readApiErrorDetail, readTaskOrApiErrorDetail } from '@core/api/errorPayloads.ts';
import { APIError } from '@core/apiError.ts';
import { i18n } from '@core/i18n/index.ts';
import { formatBytes } from '@core/primitives/byteSize.ts';
import { getListFormat, getResolvedLocalizationLocale } from '@core/localization/public.ts';
import { isArray, isNonEmptyString } from '@core/typeGuards.ts';
import { readPositiveIntegerOrNullValue } from '@core/types/payloadNumberReaders.ts';

const PAYLOAD_TOO_LARGE = 'payload_too_large';

const createUploadSizeError = (maximumBytes: number, files?: string | readonly string[]): APIError =>
    new APIError(413, 'Upload exceeds the configured maximum size.', {
        code: PAYLOAD_TOO_LARGE,
        payload: { error: { details: { 'upload_limit_bytes': maximumBytes, ...(typeof files === 'string' ? { 'file_name': files } : { 'file_names': files }) } } }
    });

const requireUploadSizeWithinLimit = (file: Blob, maximumBytes: number | null): void => {
    if (maximumBytes !== null && file.size > maximumBytes) {
        throw createUploadSizeError(maximumBytes, file instanceof File ? file.name : undefined);
    }
};

const resolveUploadSizeErrorMessage = <T>(failure: T): string => {
    const maximumBytes = readPositiveIntegerOrNullValue(readTaskOrApiErrorDetail(failure, 'upload_limit_bytes'));
    if (maximumBytes === null || !Number.isSafeInteger(maximumBytes)) {
        return i18n.t('common.errors.uploadSizeExceeded');
    }
    const maxSize = formatBytes(maximumBytes);
    const listedFiles = readApiErrorDetail(failure, 'file_names');
    const fileNames: string[] = [];
    for (const fileName of isArray(listedFiles) ? listedFiles : []) {
        if (isNonEmptyString(fileName)) fileNames.push(fileName);
    }
    if (fileNames.length > 1) {
        const names = getListFormat(getResolvedLocalizationLocale(), { style: 'long', type: 'conjunction' }).format(fileNames);
        return i18n.t('chat.upload.filesTooLarge', { maxSize, names });
    }
    const name = readApiErrorDetail(failure, 'file_name') ?? fileNames[0];
    return isNonEmptyString(name) ? i18n.t('chat.upload.fileTooLarge', { name, maxSize }) : i18n.t('common.errors.uploadSizeLimit', { maxSize });
};

export { PAYLOAD_TOO_LARGE, createUploadSizeError, requireUploadSizeWithinLimit, resolveUploadSizeErrorMessage };
