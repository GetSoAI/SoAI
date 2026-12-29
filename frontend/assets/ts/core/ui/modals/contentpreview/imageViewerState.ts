/* SoAI - Content preview image viewer scene state [frontend/assets/ts/core/ui/modals/contentpreview/imageViewerState.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import { ResourceTracker } from '@core/resourcetracker/service.ts';
import { createContentPreviewImageViewportState, formatImageViewportTransform, formatImageViewportZoom } from '@core/ui/modals/contentpreview/imageViewerViewportState.ts';
import { applyContentPreviewImageViewerMetadata } from '@core/ui/modals/contentpreview/imageViewerMetadataState.ts';
import type { ContentPreviewImageViewerRefs } from '@core/ui/modals/contentpreview/imageViewerDom.ts';
import { computeMinimapProjection } from '@core/ui/modals/contentpreview/imageViewerMinimapProjection.ts';
import { createContentPreviewImageViewerMinimap } from '@core/ui/modals/contentpreview/imageViewerMinimap.ts';
import type { ContentPreviewImageViewerState, ContentPreviewImageViewportTransform } from '@core/ui/modals/contentpreview/imageViewerStateTypes.ts';
import type { ContentPreviewImageMetadata, ContentPreviewSourceReference } from '@core/ui/modals/contentpreview/types.ts';

const createContentPreviewImageViewerState = ({ refs, sourceUrl, imageMetadata, onImageStatus, title, sourceReference, initialTransform }: Readonly<{ refs: ContentPreviewImageViewerRefs; sourceUrl: string; imageMetadata: ContentPreviewImageMetadata | null; onImageStatus: (status: 'ready' | 'failed') => void; title: string; sourceReference: ContentPreviewSourceReference | null; initialTransform?: ContentPreviewImageViewportTransform | undefined }>): ContentPreviewImageViewerState => {
    const resources = new ResourceTracker();
    const minimap = createContentPreviewImageViewerMinimap({ refs, resources });

    let imageWidth = 0;
    let imageHeight = 0;
    let metadataAbort: AbortController | null = null;
    let loadDeadline: number | null = null;
    const clearLoadDeadline = (): void => {
        if (loadDeadline !== null) {
            resources.clearTimeout(loadDeadline);
            loadDeadline = null;
        }
    };

    const viewportState = createContentPreviewImageViewportState({
        viewport: refs.viewport,
        readImageSize: () => ({ width: imageWidth, height: imageHeight }),
        scheduleMinimapHide: minimap.scheduleHide,
        render: (transform, geometry, showMinimap) => {
            refs.stage.style.transform = formatImageViewportTransform(transform);
            if (!refs.viewport.hidden) refs.zoom.value.textContent = formatImageViewportZoom(transform.scale);
            if (showMinimap) {
                minimap.setVisible(true);
                minimap.scheduleHide(900);
            }
            const minimapWidth = refs.minimapFrame.clientWidth;
            const minimapHeight = refs.minimapFrame.clientHeight;
            if (!minimap.isVisible() || !imageWidth || !imageHeight || !geometry.viewportWidth || !geometry.viewportHeight || !minimapWidth || !minimapHeight) return;
            const projection = computeMinimapProjection(imageWidth, imageHeight, geometry.viewportWidth, geometry.viewportHeight, minimapWidth, minimapHeight, transform.scale, transform.offsetX, transform.offsetY);
            refs.minimapViewport.style.transform = `translate3d(${projection.translateX}px, ${projection.translateY}px, 0)`;
            refs.minimapViewport.style.width = `${projection.width}px`;
            refs.minimapViewport.style.height = `${projection.height}px`;
            refs.minimapZoom.textContent = projection.zoomLabel;
        }
    });

    const handleImageLoad = (): void => {
        clearLoadDeadline();
        imageWidth = refs.image.naturalWidth;
        imageHeight = refs.image.naturalHeight;
        refs.stage.style.width = `${imageWidth}px`;
        refs.stage.style.height = `${imageHeight}px`;
        refs.resolution.value.textContent = `${imageWidth}x${imageHeight}`;
        if (imageWidth && imageHeight) {
            const scale = Math.min(96 / imageWidth, 64 / imageHeight);
            refs.minimapFrame.style.width = `${Math.max(64, Math.round(imageWidth * scale))}px`;
            refs.minimapFrame.style.height = `${Math.max(44, Math.round(imageHeight * scale))}px`;
        }

        viewportState.setImage(initialTransform);
        refs.stage.classList.add('is-ready');
        onImageStatus('ready');
        minimap.setVisible(false);
        applyContentPreviewImageViewerMetadata({
            refs,
            sourceUrl,
            title,
            sourceReference,
            imageMetadata,
            metadataAbort,
            setMetadataAbort: (controller: AbortController | null): void => {
                metadataAbort = controller;
            },
            handleMetadataReady: (): void => {
                refs.info.classList.add('is-ready');
                viewportState.handleResize();
            }
        });
    };

    const handleImageError = (): void => {
        clearLoadDeadline();
        metadataAbort?.abort();
        metadataAbort = null;
        imageWidth = 0;
        imageHeight = 0;
        viewportState.setImage();
        refs.stage.classList.remove('is-ready');
        onImageStatus('failed');
        refs.info.classList.add('is-ready');
        refs.resolution.value.textContent = i18n.t('common.unknown');
        refs.format.value.textContent = i18n.t('common.unknown');
        refs.size.value.textContent = i18n.t('common.unknown');
        if (!refs.viewport.hidden) refs.zoom.value.textContent = i18n.t('common.unknown');
    };

    resources.addEventListener(refs.image, 'load', handleImageLoad);
    resources.addEventListener(refs.image, 'error', handleImageError);

    const state: ContentPreviewImageViewerState = Object.freeze({
        ...viewportState,
        handleImageLoad,
        handleImageError,
        dispose: (): void => {
            viewportState.dispose();
            metadataAbort?.abort();
            metadataAbort = null;
            minimap.dispose();
            resources.cleanup();
        }
    });

    if (refs.image.complete) {
        if (refs.image.naturalWidth > 0) {
            handleImageLoad();
        } else {
            handleImageError();
        }
    }

    if (!refs.image.complete) {
        loadDeadline = resources.setTimeout(() => {
            handleImageError();
            refs.image.removeAttribute('src');
        }, 30000);
    }

    return state;
};

export { createContentPreviewImageViewerState };
