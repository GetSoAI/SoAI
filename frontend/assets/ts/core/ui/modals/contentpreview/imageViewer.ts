/* SoAI - Content preview image viewer [frontend/assets/ts/core/ui/modals/contentpreview/imageViewer.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { ImageViewerGestureActions } from '@core/ui/modals/contentpreview/imageViewerPaging.ts';
import { i18n } from '@core/i18n/index.ts';
import { formatImageViewportZoom } from '@core/ui/modals/contentpreview/imageViewerViewportState.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { loadContentPreviewImage, prepareImageScene, slideImageScene, waitForImageSceneTransition } from '@core/ui/modals/contentpreview/imageViewerScene.ts';
import { createContentPreviewImageViewerDom, updateContentPreviewImageNavigation, updateContentPreviewImageSeed, type ContentPreviewImageViewerRefs } from '@core/ui/modals/contentpreview/imageViewerDom.ts';
import { createContentPreviewImageViewerGestures } from '@core/ui/modals/contentpreview/imageViewerGestures.ts';
import type { ContentPreviewImageViewportTransform } from '@core/ui/modals/contentpreview/imageViewerStateTypes.ts';
import { createContentPreviewImageViewerState } from '@core/ui/modals/contentpreview/imageViewerState.ts';
import { createMediaErrorBanner, hideMediaError, showMediaError } from '@core/ui/modals/contentpreview/mediaErrorBanner.ts';
import type { ContentPreviewImageMetadata, ContentPreviewImageNavigation, ContentPreviewImageNavigationDirection, ContentPreviewSourceReference } from '@core/ui/modals/contentpreview/types.ts';

type MountArguments = Readonly<{
    actions: Pick<ImageViewerGestureActions, 'requestNavigation' | 'requestClose'>;
    onEditorAvailabilityChange?: (available: boolean) => void;
    container: HTMLElement;
    sourceUrl: string;
    title: string;
    imageMetadata: ContentPreviewImageMetadata | null;
    imageNavigation: ContentPreviewImageNavigation | null;
    initialTransform?: ContentPreviewImageViewportTransform | undefined;
    sourceReference: ContentPreviewSourceReference | null;
}>;

type ContentPreviewImageNavigationUpdate = Readonly<{
    imageNavigation?: ContentPreviewImageNavigation | null;
    sourceUrl: string;
    title: string;
    imageMetadata: ContentPreviewImageMetadata | null;
    sourceReference: ContentPreviewSourceReference | null;
}>;

type ImageEditorViewerMode = 'view' | 'pan' | 'draw';
type ImageEditorViewerInteraction = Readonly<{ isInteractionIdle: () => boolean; cancelTouchStroke: (pointerId: number) => void }>;
type ContentPreviewImageEditorSurface = Pick<ContentPreviewImageViewerRefs, 'stage' | 'info' | 'image' | 'viewport'>;

type ContentPreviewImageViewerController = Readonly<{
    beginNavigation: (direction: ContentPreviewImageNavigationDirection, loadingLabel: string) => void;
    completeNavigation: (update: ContentPreviewImageNavigationUpdate, direction: ContentPreviewImageNavigationDirection) => Promise<boolean>;
    cancelNavigation: () => void;
    getTransform: () => ContentPreviewImageViewportTransform;
    getEditorSurface: () => ContentPreviewImageEditorSurface | null;
    setComparisonActive: (active: boolean) => void;
    setEditorMode: (mode: ImageEditorViewerMode) => void;
    setEditorInteraction: (interaction: ImageEditorViewerInteraction | null) => void;
    dispose: () => void;
}>;

const IMAGE_LOADING_OVERLAY_DELAY_MS = 250;

const setNavigationButtonsDisabled = (refs: ContentPreviewImageViewerRefs, disabled: boolean): void => {
    if (refs.previousButton) {
        refs.previousButton.disabled = disabled;
    }
    if (refs.nextButton) {
        refs.nextButton.disabled = disabled;
    }
};

export const mountContentPreviewImageViewer = ({ actions, onEditorAvailabilityChange, container, sourceUrl, title, imageMetadata, imageNavigation, sourceReference, initialTransform }: MountArguments): ContentPreviewImageViewerController => {
    const url = sourceUrl.trim();
    if (!url) {
        throw new Error('Image viewer sourceUrl must be non-empty');
    }

    let refs = createContentPreviewImageViewerDom(container, url, title, imageNavigation, sourceReference);
    const errorBanner = createMediaErrorBanner(refs.scene);
    updateContentPreviewImageSeed(refs, imageMetadata?.seed);
    let pendingDirection: ContentPreviewImageNavigationDirection | null = null;
    const handleImageStatus = (status: 'ready' | 'failed'): void => {
        if (status === 'failed') showMediaError(errorBanner);
        else hideMediaError(errorBanner);
        onEditorAvailabilityChange?.(status === 'ready' && pendingDirection === null);
    };
    let state = createContentPreviewImageViewerState({ refs, sourceUrl: url, imageMetadata, onImageStatus: handleImageStatus, title, sourceReference, initialTransform });
    let loadingOverlayTimeout: ReturnType<typeof setTimeout> | null = null;
    let disposed = false;
    let navigationOffset = 0;
    let navigationAbort: AbortController | null = null;
    let currentNavigation = imageNavigation;
    let comparisonActive = false;
    let editorMode: ImageEditorViewerMode = 'view';
    let editorInteraction: ImageEditorViewerInteraction | null = null;
    const gestureActions: ImageViewerGestureActions = {
        canNavigate: () => editorMode === 'view' && currentNavigation !== null,
        allowsTouchPaging: () => editorMode === 'view',
        isBlocked: () => disposed || comparisonActive || pendingDirection !== null || editorInteraction?.isInteractionIdle() === false,
        drawingOwnsSinglePointer: () => editorMode === 'draw',
        releaseTouchStroke: (pointerId) => editorInteraction?.cancelTouchStroke(pointerId),
        requestClose: actions.requestClose,
        requestNavigation: (direction, offset) => {
            navigationOffset = offset;
            actions.requestNavigation(direction, offset);
        }
    };
    let gestures = createContentPreviewImageViewerGestures({ refs, state, actions: gestureActions });

    const hideLoadingOverlay = (): boolean => {
        if (loadingOverlayTimeout !== null) {
            clearTimeout(loadingOverlayTimeout);
            loadingOverlayTimeout = null;
        }
        const wasVisible = refs.loadingOverlay.classList.contains('is-visible');
        refs.loadingOverlay.classList.remove('is-visible');
        return wasVisible;
    };

    const restoreMetadata = (): void => {
        refs.metadata.classList.remove('is-loading');
        refs.metadataItems.inert = false;
        refs.loadingPath.textContent = '';
    };

    const beginNavigation = (direction: ContentPreviewImageNavigationDirection, loadingPath: string): void => {
        if (disposed || pendingDirection !== null || editorMode !== 'view') {
            return;
        }
        pendingDirection = direction;
        onEditorAvailabilityChange?.(false);
        navigationAbort?.abort();
        navigationAbort = new AbortController();
        gestures.suspend();
        refs.scene.style.transform = `translate3d(${navigationOffset}px, 0, 0)`;
        refs.loadingPath.textContent = loadingPath;
        refs.metadata.classList.add('is-loading');
        refs.metadataItems.inert = true;
        setNavigationButtonsDisabled(refs, true);
        loadingOverlayTimeout = setTimeout(() => {
            refs.loadingOverlay.classList.add('is-visible');
        }, IMAGE_LOADING_OVERLAY_DELAY_MS);
    };

    const completeNavigation = async (update: ContentPreviewImageNavigationUpdate, direction: ContentPreviewImageNavigationDirection): Promise<boolean> => {
        if (disposed) {
            return false;
        }
        const controller = navigationAbort;
        if (pendingDirection !== direction || !controller) {
            throw new Error('Image navigation completion does not match the active transition');
        }
        const nextUrl = update.sourceUrl.trim();
        if (!nextUrl) {
            throw new Error('Adjacent image sourceUrl must be non-empty');
        }
        try {
            const incomingImage = await loadContentPreviewImage(nextUrl, update.title, refs.viewer.ownerDocument, controller.signal);
            if (hideLoadingOverlay()) {
                await waitForImageSceneTransition(refs.loadingOverlay, controller.signal);
            }
            const incomingRefs = prepareImageScene(refs, incomingImage);
            await slideImageScene(refs, incomingRefs, direction, navigationOffset, controller.signal);
            if (controller.signal.aborted) {
                return false;
            }
            gestures.dispose();
            state.dispose();
            refs.scene.replaceWith(incomingRefs.scene);
            refs = incomingRefs;
            refs.scene.appendChild(errorBanner);
            refs.minimapImage.src = nextUrl;
            refs.viewer.setAttribute('aria-label', update.title);
            if (refs.sourceReference && update.sourceReference) {
                refs.sourceReference.value.textContent = update.sourceReference.value;
            }
            state = createContentPreviewImageViewerState({ refs, sourceUrl: nextUrl, imageMetadata: update.imageMetadata, onImageStatus: handleImageStatus, title: update.title, sourceReference: update.sourceReference });
            gestures = createContentPreviewImageViewerGestures({ refs, state, actions: gestureActions });
            restoreMetadata();
            pendingDirection = null;
            navigationOffset = 0;
            navigationAbort = null;
            currentNavigation = update.imageNavigation ?? null;
            updateContentPreviewImageNavigation(refs, currentNavigation);
            updateContentPreviewImageSeed(refs, update.imageMetadata?.seed);
            setNavigationButtonsDisabled(refs, false);
            onEditorAvailabilityChange?.(state.isReady());
            return true;
        } catch (error) {
            const runtimeError = ensureError(error);
            if (controller.signal.aborted) {
                return false;
            }
            throw runtimeError;
        }
    };

    const cancelNavigation = (): void => {
        if (pendingDirection === null) {
            return;
        }
        pendingDirection = null;
        navigationAbort?.abort();
        navigationAbort = null;
        navigationOffset = 0;
        gestures.cancel();
        hideLoadingOverlay();
        restoreMetadata();
        setNavigationButtonsDisabled(refs, false);
        onEditorAvailabilityChange?.(state.isReady());
    };

    const dispose = (): void => {
        disposed = true;
        pendingDirection = null;
        navigationAbort?.abort();
        navigationAbort = null;
        hideLoadingOverlay();
        gestures.dispose();
        state.dispose();
        container.textContent = '';
    };

    return Object.freeze({
        beginNavigation,
        completeNavigation,
        cancelNavigation,
        getTransform: () => state.getTransform(),
        getEditorSurface: (): ContentPreviewImageEditorSurface | null => (disposed || pendingDirection !== null || !state.isReady() ? null : refs),
        setComparisonActive: (active: boolean): void => {
            if (comparisonActive === active || disposed) return;
            if (active) {
                gestures.suspend(true);
                const { scale, offsetX, offsetY } = state.getTransform();
                if (state.isReady()) state.applyTransform(scale, offsetX, offsetY, false);
            } else {
                state.handleResize();
                refs.zoom.value.textContent = state.isReady() ? formatImageViewportZoom(state.getTransform().scale) : i18n.t('common.unknown');
            }
            comparisonActive = active;
        },
        setEditorMode: (mode: ImageEditorViewerMode): void => {
            if (mode === editorMode || disposed) return;
            gestures.cancel();
            editorMode = mode;
        },
        setEditorInteraction: (interaction: ImageEditorViewerInteraction | null): void => {
            editorInteraction = disposed ? null : interaction;
        },
        dispose
    });
};

export type { ContentPreviewImageEditorSurface, ContentPreviewImageNavigationUpdate, ContentPreviewImageViewerController, ImageEditorViewerInteraction, ImageEditorViewerMode };
