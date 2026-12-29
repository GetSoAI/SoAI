/* SoAI - Synchronized image comparison viewport and divider [frontend/assets/ts/core/ui/modals/contentpreview/imageComparisonViewport.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import { measureViewportBox, measureViewportPoint } from '@core/layout/elementGeometry.ts';
import { clampNumber } from '@core/primitives/clampNumber.ts';
import { ResourceTracker } from '@core/resourcetracker/service.ts';
import { createContentPreviewImageViewerGestures } from '@core/ui/modals/contentpreview/imageViewerGestures.ts';
import { createContentPreviewImageViewportState, formatImageViewportTransform, formatImageViewportZoom } from '@core/ui/modals/contentpreview/imageViewerViewportState.ts';

const DEFAULT_DIVIDER_POSITION = 50;

const createImageComparisonViewport = (documentRef: Document, zoomValue: HTMLElement) => {
    const resources = new ResourceTracker();
    const root = documentRef.createElement('div');
    root.className = 'content-preview-comparison-images';
    root.hidden = true;
    const viewport = documentRef.createElement('div');
    viewport.className = 'content-preview-comparison-viewport';
    const scene = documentRef.createElement('div');
    scene.className = 'content-preview-image-scene';
    const layers = documentRef.createElement('div');
    layers.className = 'content-preview-comparison-layers';
    const originalLayer = documentRef.createElement('div');
    originalLayer.className = 'content-preview-comparison-original-layer';
    const modifiedLayer = documentRef.createElement('div');
    modifiedLayer.className = 'content-preview-comparison-modified-layer';
    layers.append(modifiedLayer, originalLayer);
    scene.append(layers);
    viewport.append(scene);
    const divider = documentRef.createElement('input');
    divider.type = 'range';
    divider.dir = 'ltr';
    divider.min = '0';
    divider.max = '100';
    divider.className = 'content-preview-comparison-divider';
    divider.setAttribute('aria-label', i18n.t('contentPreview.comparison.divider'));
    const seam = documentRef.createElement('div');
    seam.className = 'split-divider split-divider--compact content-preview-comparison-seam';
    seam.setAttribute('aria-hidden', 'true');
    const grip = documentRef.createElement('span');
    grip.className = 'split-divider__grip';
    seam.append(grip);
    root.append(viewport, divider, seam);

    let pair: Readonly<{ original: HTMLImageElement; modified: HTMLImageElement }> | null = null;
    let drag: { pointerId: number; grabOffset: number } | null = null;
    let dividerPosition = DEFAULT_DIVIDER_POSITION;
    let renderedWidth = 0;
    let renderedHeight = 0;
    const state = createContentPreviewImageViewportState({
        viewport,
        readImageSize: () => {
            if (pair === null || !viewport.clientWidth || !viewport.clientHeight) return { width: 0, height: 0 };
            const originalRatio = pair.original.naturalWidth / pair.original.naturalHeight;
            const modifiedRatio = pair.modified.naturalWidth / pair.modified.naturalHeight;
            const fitWidth = Math.min(viewport.clientWidth, viewport.clientHeight * Math.max(originalRatio, modifiedRatio));
            const fitHeight = Math.min(viewport.clientHeight, viewport.clientWidth / Math.min(originalRatio, modifiedRatio));
            const referenceScale = Math.min(fitWidth / pair.modified.naturalWidth, fitHeight / pair.modified.naturalHeight);
            return { width: fitWidth / referenceScale, height: fitHeight / referenceScale };
        },
        render: (transform, geometry) => {
            layers.style.setProperty('--comparison-transform', formatImageViewportTransform(transform));
            if (renderedWidth !== geometry.imageWidth || renderedHeight !== geometry.imageHeight) {
                renderedWidth = geometry.imageWidth;
                renderedHeight = geometry.imageHeight;
                layers.style.setProperty('--comparison-width', `${renderedWidth}px`);
                layers.style.setProperty('--comparison-height', `${renderedHeight}px`);
            }
            zoomValue.textContent = formatImageViewportZoom(transform.scale);
        }
    });
    const gestures = createContentPreviewImageViewerGestures({
        refs: { viewport, scene, stage: layers },
        state,
        actions: { canNavigate: () => false, allowsTouchPaging: () => false, isBlocked: () => root.hidden, requestNavigation: () => {}, requestClose: () => {} }
    });

    const setDividerPosition = (position: number): void => {
        const steppedPosition = Math.round(position);
        if (divider.valueAsNumber !== steppedPosition) divider.valueAsNumber = steppedPosition;
        dividerPosition = position;
        root.style.setProperty('--comparison-position', `${String(position)}%`);
    };
    const releaseDivider = (): void => {
        const active = drag;
        drag = null;
        seam.removeAttribute('data-pointer-hover');
        if (active && seam.hasPointerCapture(active.pointerId)) seam.releasePointerCapture(active.pointerId);
    };

    resources.addEventListener(divider, 'input', () => setDividerPosition(divider.valueAsNumber));
    resources.addEventListener(seam, 'pointerdown', (event) => {
        if (!(event instanceof PointerEvent) || event.button !== 0 || drag !== null) return;
        const bounds = measureViewportBox(root);
        if (!bounds.width) return;
        event.preventDefault();
        drag = { pointerId: event.pointerId, grabOffset: measureViewportPoint(event).x - bounds.left - (dividerPosition / 100) * bounds.width };
        seam.setPointerCapture(event.pointerId);
        seam.setAttribute('data-pointer-hover', '');
        divider.focus({ preventScroll: true });
    });
    resources.addEventListener(seam, 'pointermove', (event) => {
        if (!(event instanceof PointerEvent) || drag?.pointerId !== event.pointerId) return;
        const bounds = measureViewportBox(root);
        if (!bounds.width) return;
        setDividerPosition(clampNumber(((measureViewportPoint(event).x - bounds.left - drag.grabOffset) / bounds.width) * 100, 0, 100));
    });
    const endPointer = (event: Event): void => {
        if (event instanceof PointerEvent && drag?.pointerId === event.pointerId) releaseDivider();
    };
    for (const event of ['pointerup', 'pointercancel', 'lostpointercapture']) resources.addEventListener(seam, event, endPointer);
    resources.addEventListener(documentRef, 'visibilitychange', () => {
        if (documentRef.hidden) releaseDivider();
    });

    return {
        root,
        divider,
        setMode: (next: string): void => {
            if (next !== 'split') releaseDivider();
            divider.hidden = seam.hidden = next !== 'split';
        },
        setPair: (original: HTMLImageElement, modified: HTMLImageElement): void => {
            gestures.suspend();
            releaseDivider();
            if (pair?.modified !== modified) modifiedLayer.replaceChildren(modified);
            originalLayer.replaceChildren(original);
            pair = { original, modified };
            root.hidden = false;
            state.setImage();
        },
        reset: (): void => {
            gestures.suspend();
            releaseDivider();
            root.hidden = true;
            pair = null;
            originalLayer.replaceChildren();
            modifiedLayer.replaceChildren();
            state.setImage();
            setDividerPosition(DEFAULT_DIVIDER_POSITION);
        },
        dispose: (): void => {
            gestures.dispose();
            state.dispose();
            resources.cleanup();
        }
    };
};

export { createImageComparisonViewport };
