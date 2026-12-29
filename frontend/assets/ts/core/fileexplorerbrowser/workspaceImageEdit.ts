/* SoAI - Drawing on a workspace image from any preview [frontend/assets/ts/core/fileexplorerbrowser/workspaceImageEdit.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { ApiClient } from '@core/api/service.ts';
import { loadWebuiPermissionsSnapshot } from '@core/access/webuiPermissions.ts';
import { buildFileExplorerDeepLink, fileExplorerRevealTarget } from '@core/fileexplorerbrowser/deepLinks.ts';
import { createImageCopyEdit } from '@core/fileexplorerbrowser/imageCopyEdit.ts';
import { basenameVirtualPath } from '@core/fileexplorerbrowser/paths.ts';
import { downloadFileExplorerPath } from '@core/fileexplorerbrowser/pathDownload.ts';
import { i18n } from '@core/i18n/index.ts';
import { identifyStaticRasterImage } from '@core/media/staticRasterImage.ts';
import { resolveFileExplorerPreviewHeaderDescription } from '@core/ui/modals/contentpreview/headerDescriptions.ts';
import type { ContentPreviewImageEditAccess } from '@core/ui/modals/contentpreview/imageEditMenu.ts';
import { createMediaContentPreviewRequest } from '@core/ui/modals/contentpreview/requestFactories.ts';
import type { ContentPreviewImageEdit, ContentPreviewMediaRequest } from '@core/ui/modals/contentpreview/types.ts';
import { showNotification } from '@core/ui/notifications/notifications.ts';

type WorkspaceImageFiles = Pick<ApiClient['fileExplorer'], 'download' | 'metadata' | 'upload'>;

const createSavedCopyPreview = (files: WorkspaceImageFiles, source: ContentPreviewMediaRequest, path: string, blob: Blob): ContentPreviewMediaRequest => {
    const sourceUrl = URL.createObjectURL(blob);
    return createMediaContentPreviewRequest({
        owner: source.owner,
        scope: source.scope,
        type: 'image',
        headerDescription: resolveFileExplorerPreviewHeaderDescription({ typeId: 'pngImage', mimeType: blob.type }),
        title: basenameVirtualPath(path),
        sourceUrl,
        onSourceUrlRelease: () => URL.revokeObjectURL(sourceUrl),
        imageMetadata: { contentType: blob.type, contentLength: blob.size },
        imageNavigation: source.imageNavigation ?? null,
        sourceReference: { type: 'path', value: path },
        shareSource: { type: 'workspace', path },
        openSourceUrl: buildFileExplorerDeepLink(fileExplorerRevealTarget(path)),
        onRequestDownload: async (signal) => await downloadFileExplorerPath(files, path, { signal })
    });
};

const createWorkspaceImageEditAccess = (files: WorkspaceImageFiles): ContentPreviewImageEditAccess => ({
    loadGrantedActions: async (signal) => (await loadWebuiPermissionsSnapshot({ signal })).grantedActions,
    createDrawing: async (request, path, signal): Promise<ContentPreviewImageEdit | null> => {
        const raster = await identifyStaticRasterImage((await files.download(path, { signal })).body, signal);
        if (raster === null) {
            showNotification(i18n.t('drawing.unsupportedImage'), 'error');
            return null;
        }
        return createImageCopyEdit({
            transport: {
                upload: async (file, directory, activeSignal) => await files.upload(file, directory, { signal: activeSignal }),
                metadata: async (copyPath, activeSignal) => await files.metadata(copyPath, { signal: activeSignal }),
                download: async (copyPath, activeSignal) => await files.download(copyPath, { signal: activeSignal })
            },
            sourcePath: path,
            raster,
            showNotification,
            prepareCopy: (copyPath, blob) => createSavedCopyPreview(files, request, copyPath, blob)
        });
    }
});

export { createWorkspaceImageEditAccess };
