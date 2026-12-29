/* SoAI - Drawing edits saved as image copies in Files [frontend/assets/ts/core/fileexplorerbrowser/imageCopyEdit.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { errorHandler } from '@core/errorHandler.ts';
import { throwIfAborted } from '@core/errors/abort.ts';
import { EditedImageUpload, EditedImageUploadError, type EditedImageUploadTransport } from '@core/fileexplorerbrowser/editedImageUpload.ts';
import { resolveFileExplorerBrowserStatusMessage } from '@core/fileexplorerbrowser/errorMessages.ts';
import { i18n } from '@core/i18n/index.ts';
import { identifyStaticRasterImage, type StaticRasterImage } from '@core/media/staticRasterImage.ts';
import { resolveHandledOperationCause } from '@core/operationErrorNotifier.ts';
import type { ContentPreviewImageEdit, ContentPreviewMediaRequest } from '@core/ui/modals/contentpreview/types.ts';
import type { NotificationType } from '@core/ui/notifications/notifications.ts';

type ImageCopyEditOptions = Readonly<{
    transport: EditedImageUploadTransport;
    sourcePath: string;
    raster: StaticRasterImage;
    showNotification: (message: string, type: NotificationType) => void;
    prepareCopy: (path: string, blob: Blob, raster: StaticRasterImage) => ContentPreviewMediaRequest;
    onSaved?: () => void;
}>;

const IMAGE_COPY_LIMITS = Object.freeze({ side: 8192, pixels: 16_000_000 });

const saveFailureMessage = (error: Error): string => {
    if (error instanceof EditedImageUploadError) {
        if (error.type === 'names-exhausted') return i18n.t('drawing.nameExhausted');
        return resolveHandledOperationCause(error.cause) ?? i18n.t('drawing.saveUncertain');
    }
    return resolveFileExplorerBrowserStatusMessage(error, {
        forbidden: () => i18n.t('fileExplorer.errors.http.403'),
        missing: () => i18n.t('fileExplorer.errors.http.404'),
        precondition: () => i18n.t('fileExplorer.errors.http.412'),
        unprocessable: (message) => message,
        fallback: () => i18n.t('drawing.exportFailed')
    });
};

const createImageCopyEdit = ({ transport, sourcePath, raster, showNotification, prepareCopy, onSaved }: ImageCopyEditOptions): ContentPreviewImageEdit => {
    const upload = new EditedImageUpload(transport, sourcePath);
    return {
        encodedWidth: raster.width,
        encodedHeight: raster.height,
        limits: IMAGE_COPY_LIMITS,
        save: async (blob, signal) => {
            const exported = await identifyStaticRasterImage(blob, signal);
            if (exported?.mimeType !== 'image/png') throw new Error('Image export did not produce a static PNG');
            const path = await upload.save(blob, signal);
            throwIfAborted(signal);
            const request = prepareCopy(path, blob, exported);
            showNotification(i18n.t('fileExplorer.modal.saveSuccess'), 'success');
            onSaved?.();
            return request;
        },
        onSaveError: (error) => {
            errorHandler.warn('ImageCopyEdit', 'Edited image save did not complete', error);
            showNotification(saveFailureMessage(error), 'error');
        }
    };
};

export { createImageCopyEdit };
