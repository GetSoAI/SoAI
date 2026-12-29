/* SoAI - Image preview editing options and their availability [frontend/assets/ts/core/ui/modals/contentpreview/imageEditOptions.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { studioAccess } from '@core/studio/access.ts';
import { hasStudioRoute } from '@core/studio/presentation.ts';
import type { ContentPreviewMediaRequest, ContentPreviewOpenRequest } from '@core/ui/modals/contentpreview/types.ts';

type ContentPreviewImageEditOptions = Readonly<{ studio: boolean; draw: boolean }>;

const NO_IMAGE_EDIT_OPTIONS: ContentPreviewImageEditOptions = Object.freeze({ studio: false, draw: false });
const EDITABLE_CONTENT_TYPES: ReadonlySet<string> = new Set(['image/png', 'image/jpeg', 'image/webp']);

const hasEditableContentType = (request: ContentPreviewMediaRequest): boolean => {
    const contentType = request.imageMetadata?.contentType?.split(';', 1)[0]?.trim().toLowerCase();
    return !contentType || EDITABLE_CONTENT_TYPES.has(contentType);
};

const supportedImageEditOptions = (request: ContentPreviewOpenRequest | null): ContentPreviewImageEditOptions => {
    if (request?.type !== 'image') return NO_IMAGE_EDIT_OPTIONS;
    const { imageEdit, studioEdit } = request;
    const hasEditableWorkspaceImage = request.resolveWorkspacePath != null && hasEditableContentType(request);
    return {
        studio: studioEdit !== 'unavailable' && (studioEdit !== undefined || hasEditableWorkspaceImage) && hasStudioRoute(),
        draw: imageEdit !== 'unavailable' && (imageEdit !== undefined || hasEditableWorkspaceImage)
    };
};

const permittedImageEditOptions = (supported: ContentPreviewImageEditOptions, grantedActions: ReadonlySet<string>): ContentPreviewImageEditOptions => {
    const access = studioAccess(grantedActions);
    return {
        studio: supported.studio && access.submit && access.readFiles,
        draw: supported.draw && access.readFiles && grantedActions.has('FILE_EXPLORER_WRITE')
    };
};

const supportsImageEditing = (request: ContentPreviewOpenRequest | null): boolean => {
    const { studio, draw } = supportedImageEditOptions(request);
    return studio || draw;
};

export { permittedImageEditOptions, supportedImageEditOptions, supportsImageEditing };
export type { ContentPreviewImageEditOptions };
