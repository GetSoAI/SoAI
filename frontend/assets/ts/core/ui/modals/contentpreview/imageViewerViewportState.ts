/* SoAI - Shared image viewport transform state [frontend/assets/ts/core/ui/modals/contentpreview/imageViewerViewportState.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { clampNumber } from '@core/primitives/clampNumber.ts';
import { ResourceTracker } from '@core/resourcetracker/service.ts';
import { CONTENT_PREVIEW_IMAGE_MAX_SCALE, computeFitScale, resolveViewerOffsets, type Point } from '@core/ui/modals/contentpreview/imageViewerGeometry.ts';
import type { ContentPreviewImageViewportState, ContentPreviewImageViewportTransform } from '@core/ui/modals/contentpreview/imageViewerStateTypes.ts';

type ViewportOptions = Readonly<{
    viewport: HTMLElement;
    readImageSize: () => Readonly<{ width: number; height: number }>;
    render: (transform: ContentPreviewImageViewportTransform, geometry: ReturnType<ContentPreviewImageViewportState['getGeometry']>, showMinimap: boolean) => void;
    scheduleMinimapHide?: (delayMs: number) => void;
}>;

const createContentPreviewImageViewportState = ({ viewport, readImageSize, render, scheduleMinimapHide }: ViewportOptions) => {
    const resources = new ResourceTracker();
    let imageWidth = 0;
    let imageHeight = 0;
    let scale = 1;
    let offsetX = 0;
    let offsetY = 0;
    let fitMode = false;
    let previousViewportWidth = 0;
    let previousViewportHeight = 0;
    const resizeListeners = new Set<() => void>();
    let initialTransform: ContentPreviewImageViewportTransform | undefined;
    const maxScale = CONTENT_PREVIEW_IMAGE_MAX_SCALE;
    const resolveOffsets = (nextScale: number, nextOffsetX: number, nextOffsetY: number): Point => {
        const viewportWidth = viewport.clientWidth;
        const viewportHeight = viewport.clientHeight;
        if (!imageWidth || !imageHeight || !viewportWidth || !viewportHeight) {
            return { x: nextOffsetX, y: nextOffsetY };
        }
        return resolveViewerOffsets(imageWidth, imageHeight, viewportWidth, viewportHeight, nextScale, nextOffsetX, nextOffsetY);
    };

    const computeFitScaleValue = (): number => {
        const viewportWidth = viewport.clientWidth;
        const viewportHeight = viewport.clientHeight;
        if (!imageWidth || !imageHeight || !viewportWidth || !viewportHeight) {
            return scale;
        }
        return computeFitScale(imageWidth, imageHeight, viewportWidth, viewportHeight);
    };

    const applyTransform = (nextScale: number, nextOffsetX: number, nextOffsetY: number, showMinimap: boolean, elastic = false): boolean => {
        if (![nextScale, nextOffsetX, nextOffsetY].every(Number.isFinite) || nextScale <= 0) {
            throw new Error('Image transform requires finite coordinates and a positive scale');
        }
        const minimum = computeFitScaleValue();
        const clampedScale = clampNumber(nextScale, elastic ? minimum * 0.84 : minimum, elastic ? maxScale * 1.08 : maxScale);
        const clampedOffsets = elastic ? { x: nextOffsetX, y: nextOffsetY } : resolveOffsets(clampedScale, nextOffsetX, nextOffsetY);
        if (clampedScale === scale && clampedOffsets.x === offsetX && clampedOffsets.y === offsetY) {
            return false;
        }
        scale = clampedScale;
        offsetX = clampedOffsets.x;
        offsetY = clampedOffsets.y;
        fitMode = Math.abs(scale / minimum - 1) <= 0.001;
        render(state.getTransform(), state.getGeometry(), showMinimap);
        return true;
    };

    const fitToViewport = (showMinimap: boolean): void => {
        if (!imageWidth || !imageHeight) {
            return;
        }
        fitMode = true;
        scale = computeFitScaleValue();
        const viewportWidth = viewport.clientWidth;
        const viewportHeight = viewport.clientHeight;
        offsetX = viewportWidth ? (viewportWidth - imageWidth * scale) / 2 : 0;
        offsetY = viewportHeight ? (viewportHeight - imageHeight * scale) / 2 : 0;
        render(state.getTransform(), state.getGeometry(), showMinimap);
    };

    const handleResize = (): void => {
        const viewportWidth = viewport.clientWidth;
        const viewportHeight = viewport.clientHeight;
        if (!viewportWidth || !viewportHeight || (viewportWidth === previousViewportWidth && viewportHeight === previousViewportHeight)) {
            return;
        }
        const centerX = (previousViewportWidth / 2 - offsetX) / scale - imageWidth / 2;
        const centerY = (previousViewportHeight / 2 - offsetY) / scale - imageHeight / 2;
        const { width, height } = readImageSize();
        if (!width || !height) return;
        imageWidth = width;
        imageHeight = height;
        if (fitMode) {
            fitToViewport(false);
            if (initialTransform && !initialTransform.fitMode) {
                applyTransform(initialTransform.scale, initialTransform.offsetX, initialTransform.offsetY, false);
            }
            initialTransform = undefined;
        } else {
            scale = clampNumber(scale, computeFitScaleValue(), maxScale);
            const clamped = resolveOffsets(scale, viewportWidth / 2 - (centerX + imageWidth / 2) * scale, viewportHeight / 2 - (centerY + imageHeight / 2) * scale);
            offsetX = clamped.x;
            offsetY = clamped.y;
            fitMode = Math.abs(scale / computeFitScaleValue() - 1) <= 0.001;
            render(state.getTransform(), state.getGeometry(), false);
        }
        previousViewportWidth = viewportWidth;
        previousViewportHeight = viewportHeight;
        resizeListeners.forEach((listener) => listener());
    };

    const setImage = (transform?: ContentPreviewImageViewportTransform): void => {
        ({ width: imageWidth, height: imageHeight } = readImageSize());
        previousViewportWidth = viewport.clientWidth;
        previousViewportHeight = viewport.clientHeight;
        initialTransform = transform;
        scale = 1;
        offsetX = 0;
        offsetY = 0;
        fitMode = true;
        fitToViewport(false);
        if (previousViewportWidth && previousViewportHeight) {
            if (initialTransform && !initialTransform.fitMode) applyTransform(initialTransform.scale, initialTransform.offsetX, initialTransform.offsetY, false);
            initialTransform = undefined;
        }
    };

    const state = {
        isReady: (): boolean => Boolean(imageWidth && imageHeight && viewport.clientWidth && viewport.clientHeight),
        getTransform: (): ContentPreviewImageViewportTransform => Object.freeze({ scale, offsetX, offsetY, fitMode }),
        getGeometry: () => ({ imageWidth, imageHeight, viewportWidth: viewport.clientWidth, viewportHeight: viewport.clientHeight, fitScale: computeFitScaleValue() }),
        subscribeResize: (listener: () => void): (() => void) => {
            resizeListeners.add(listener);
            return () => {
                resizeListeners.delete(listener);
            };
        },
        scheduleMinimapHide: (delayMs: number): void => {
            scheduleMinimapHide?.(delayMs);
        },
        applyTransform,
        fitToViewport,
        handleResize,
        setImage,
        dispose: (): void => {
            resizeListeners.clear();
            resources.cleanup();
        }
    };
    const observer = new ResizeObserver(handleResize);
    observer.observe(viewport);
    resources.track(observer, (tracked) => tracked.disconnect());
    return Object.freeze(state);
};

const formatImageViewportTransform = ({ scale, offsetX, offsetY }: ContentPreviewImageViewportTransform): string => `translate3d(${offsetX}px, ${offsetY}px, 0) scale(${scale})`;

const formatImageViewportZoom = (scale: number): string => `${Math.round(scale * 100)}%`;

export { createContentPreviewImageViewportState, formatImageViewportTransform, formatImageViewportZoom };
