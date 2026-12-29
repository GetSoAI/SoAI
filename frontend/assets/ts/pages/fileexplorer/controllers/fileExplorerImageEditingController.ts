/* SoAI - Files image editing eligibility and listing refresh after a saved copy [frontend/assets/ts/pages/fileexplorer/controllers/fileExplorerImageEditingController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';
import type { EditedImageUploadTransport } from '@core/fileexplorerbrowser/editedImageUpload.ts';
import { createImageCopyEdit } from '@core/fileexplorerbrowser/imageCopyEdit.ts';
import type { FileBrowserMetadata } from '@core/fileexplorerbrowser/types.ts';
import { i18n } from '@core/i18n/index.ts';
import type { StaticRasterImage } from '@core/media/staticRasterImage.ts';
import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import type { ContentPreviewImageEdit, ContentPreviewMediaRequest } from '@core/ui/modals/contentpreview/types.ts';
import type { NotificationType } from '@core/ui/notifications/notifications.ts';

type FileExplorerImageEditingHost = Readonly<{
    uploadImage: EditedImageUploadTransport['upload'];
    downloadEditedImage: EditedImageUploadTransport['download'];
    loadMetadata: (path: string, signal?: AbortSignal) => Promise<FileBrowserMetadata>;
    refreshImageListing: () => Promise<boolean>;
    showNotification: (message: string, type: NotificationType) => void;
}>;

const createFileExplorerImageEdit = (host: FileExplorerImageEditingHost, sourcePath: string, raster: StaticRasterImage, previewSignal: AbortSignal, prepareCopy: (path: string, blob: Blob, raster: StaticRasterImage) => ContentPreviewMediaRequest): ContentPreviewImageEdit => {
    const refreshListing = async (): Promise<void> => {
        try {
            await host.refreshImageListing();
        } catch (error) {
            if (previewSignal.aborted) return;
            errorHandler.warn('FileExplorerImageEdit', 'The saved copy could not be refreshed in the listing', ensureError(error));
            host.showNotification(i18n.t('fileExplorer.errors.changeRefreshFailed'), 'warning');
        }
    };
    return createImageCopyEdit({
        transport: { upload: host.uploadImage, download: host.downloadEditedImage, metadata: host.loadMetadata },
        sourcePath,
        raster,
        showNotification: host.showNotification,
        prepareCopy,
        onSaved: () => terminateHandledPromise(refreshListing())
    });
};

export { createFileExplorerImageEdit };
export type { FileExplorerImageEditingHost };
