/* SoAI - Image preview edit menu actions for Studio and drawing [frontend/assets/ts/core/ui/modals/contentpreview/imageEditMenu.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { errorHandler } from '@core/errorHandler.ts';
import { isAbortError } from '@core/errors/abort.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { LifecycleScope } from '@core/lifecycle/lifecycleScope.ts';
import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import { openAppRoute } from '@core/routing/router/openAppRoute.ts';
import { buildQueryRoute } from '@core/routing/router/queryParameters.ts';
import type { ContentPreviewImageEditing } from '@core/ui/modals/contentpreview/imageEditing.ts';
import { permittedImageEditOptions, supportedImageEditOptions, supportsImageEditing } from '@core/ui/modals/contentpreview/imageEditOptions.ts';
import { applyEditingUiState, setImageEditOptions } from '@core/ui/modals/contentpreview/modalButtons.ts';
import type { ContentPreviewMediaController } from '@core/ui/modals/contentpreview/mediaController.ts';
import type { ContentPreviewImageEdit, ContentPreviewMediaRequest, ContentPreviewOpenRequest } from '@core/ui/modals/contentpreview/types.ts';

type ContentPreviewImageEditAccess = Readonly<{
    loadGrantedActions: (signal: AbortSignal) => Promise<ReadonlySet<string>>;
    createDrawing: (request: ContentPreviewMediaRequest, path: string, signal: AbortSignal) => Promise<ContentPreviewImageEdit | null>;
}>;

type ContentPreviewImageEditMenuDependencies = Readonly<{
    access: ContentPreviewImageEditAccess;
    getCurrentRequest: () => ContentPreviewOpenRequest | null;
    requireModalRoot: () => HTMLElement;
    prepare: <Result>(prepare: (signal: AbortSignal) => Promise<Result>) => Promise<Result | null>;
    imageEditing: ContentPreviewImageEditing;
    mediaController: Pick<ContentPreviewMediaController, 'focusImageEditWhenReady' | 'getImageViewer'>;
    cancelPendingOpen: () => void;
    installSavedCopy: (saved: ContentPreviewMediaRequest) => void;
    notifyPotentialChange: () => void;
}>;

const createContentPreviewImageEditMenu = ({ access, imageEditing, mediaController, getCurrentRequest, requireModalRoot, prepare, cancelPendingOpen, installSavedCopy, notifyPotentialChange }: ContentPreviewImageEditMenuDependencies) => {
    const permissions = new LifecycleScope();
    let grantedActions: ReadonlySet<string> = new Set();

    const currentImage = (): ContentPreviewMediaRequest | null => {
        const request = getCurrentRequest();
        return request?.type === 'image' ? request : null;
    };

    const applyAvailability = (request: ContentPreviewOpenRequest): void => setImageEditOptions(requireModalRoot(), permittedImageEditOptions(supportedImageEditOptions(request), grantedActions));

    const refreshPermissions = async (): Promise<void> => {
        const run = permissions.begin();
        try {
            const actions = await access.loadGrantedActions(run.signal);
            if (!permissions.isCurrent(run)) return;
            grantedActions = actions;
            const request = currentImage();
            if (request === null) return;
            applyAvailability(request);
            applyEditingUiState(requireModalRoot(), request, imageEditing.isEditing());
        } catch (error) {
            if (permissions.isCurrent(run) && !isAbortError(error)) errorHandler.warn('ContentPreviewModal', 'Image editing permissions could not be loaded', ensureError(error));
        } finally {
            permissions.complete(run);
        }
    };

    const open = (request: ContentPreviewOpenRequest): void => {
        applyAvailability(request);
        if (supportsImageEditing(request)) terminateHandledPromise(refreshPermissions());
    };

    const editInStudio = async (): Promise<void> => {
        const request = currentImage();
        if (request === null || request.studioEdit === 'unavailable') return;
        if (request.studioEdit !== undefined) {
            request.studioEdit();
            return;
        }
        const source = request.shareSource;
        if (source?.type === 'studio') {
            openAppRoute(buildQueryRoute('#studio', { task: source.taskId, output: String(source.outputIndex + 1), intent: 'edit' }));
            return;
        }
        const resolvePath = request.resolveWorkspacePath;
        if (resolvePath == null) return;
        const image = await prepare(resolvePath);
        if (image !== null && currentImage() === request) openAppRoute(buildQueryRoute('#studio', { image }));
    };

    const startDrawing = (request: ContentPreviewMediaRequest, drawing: ContentPreviewImageEdit): void => {
        cancelPendingOpen();
        const commit = (saved: ContentPreviewMediaRequest): void => {
            installSavedCopy(saved);
            mediaController.focusImageEditWhenReady();
        };
        imageEditing.start(requireModalRoot(), request, drawing, mediaController.getImageViewer(), commit, notifyPotentialChange);
    };

    const drawOnImage = async (): Promise<void> => {
        const request = currentImage();
        if (request === null || request.imageEdit === 'unavailable') return;
        if (request.imageEdit !== undefined) {
            startDrawing(request, request.imageEdit);
            return;
        }
        const resolvePath = request.resolveWorkspacePath;
        if (resolvePath == null) return;
        const drawing = await prepare(async (signal) => await access.createDrawing(request, await resolvePath(signal), signal));
        if (drawing !== null && currentImage() === request) startDrawing(request, drawing);
    };

    return { open, applyAvailability, editInStudio, drawOnImage, close: (): void => permissions.abort() };
};

export { createContentPreviewImageEditMenu };
export type { ContentPreviewImageEditAccess };
