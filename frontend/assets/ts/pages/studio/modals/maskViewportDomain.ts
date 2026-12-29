/* SoAI - Pan, zoom and pointer ownership for the Studio mask viewport [frontend/assets/ts/pages/studio/modals/maskViewportDomain.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { dom } from '@core/dom/dom.ts';
import { measureLayoutBox, measureLayoutPoint } from '@core/layout/elementGeometry.ts';
import type { DrawingSurfacePoint } from '@core/drawing/drawingCatalog.ts';

const ZOOM_STEP = 1.25;
const MAX_ZOOM = 8;

const mountMaskViewport = (viewport: HTMLElement, layer: HTMLElement, signal: AbortSignal, mayPan: () => boolean, cancelStroke: () => void, onTransform: () => void) => {
    const points = new Map<number, DrawingSurfacePoint>();
    let scale = 1;
    let offset = { x: 0, y: 0 };
    let navigation = false;

    const render = (): void => {
        const horizontal = Math.max(0, (layer.offsetWidth * scale - viewport.clientWidth) / 2);
        const vertical = Math.max(0, (layer.offsetHeight * scale - viewport.clientHeight) / 2);
        offset = { x: Math.min(horizontal, Math.max(-horizontal, offset.x)), y: Math.min(vertical, Math.max(-vertical, offset.y)) };
        dom.setStyle(layer, 'transform', `translate(${String(offset.x)}px, ${String(offset.y)}px) scale(${String(scale)})`);
        onTransform();
    };
    const zoom = (factor: number, anchor?: DrawingSurfacePoint): void => {
        const previous = scale;
        scale = Math.max(1, Math.min(MAX_ZOOM, scale * factor));
        if (anchor !== undefined) {
            const bounds = measureLayoutBox(viewport);
            const horizontalAnchor = anchor.x - (bounds.left + bounds.width / 2);
            const verticalAnchor = anchor.y - (bounds.top + bounds.height / 2);
            offset = { x: horizontalAnchor + ((offset.x - horizontalAnchor) * scale) / previous, y: verticalAnchor + ((offset.y - verticalAnchor) * scale) / previous };
        }
        render();
    };
    const fit = (): void => {
        scale = 1;
        offset = { x: 0, y: 0 };
        render();
    };
    const adoptPointers = (): void => {
        for (const id of points.keys()) {
            if (!viewport.hasPointerCapture(id)) viewport.setPointerCapture(id);
        }
    };
    const start = (event: PointerEvent): void => {
        if (event.button !== 0) return;
        points.set(event.pointerId, measureLayoutPoint(event, viewport));
        if (points.size === 2 || mayPan()) {
            navigation = true;
            cancelStroke();
            adoptPointers();
            event.preventDefault();
        }
    };
    const move = (event: PointerEvent): void => {
        const previous = points.get(event.pointerId);
        if (previous === undefined) return;
        const next = measureLayoutPoint(event, viewport);
        points.set(event.pointerId, next);
        if (!navigation) return;
        const other = [...points.entries()].find(([id]) => id !== event.pointerId)?.[1];
        if (other === undefined) {
            offset = { x: offset.x + next.x - previous.x, y: offset.y + next.y - previous.y };
            render();
        } else {
            const distance = Math.hypot(previous.x - other.x, previous.y - other.y);
            offset = { x: offset.x + (next.x - previous.x) / 2, y: offset.y + (next.y - previous.y) / 2 };
            zoom(distance === 0 ? 1 : Math.hypot(next.x - other.x, next.y - other.y) / distance, { x: (next.x + other.x) / 2, y: (next.y + other.y) / 2 });
        }
    };
    const end = (event: PointerEvent): void => {
        points.delete(event.pointerId);
        if (points.size === 0) navigation = false;
    };
    viewport.addEventListener('pointerdown', start, { capture: true, signal });
    viewport.addEventListener('pointermove', move, { signal });
    viewport.addEventListener('pointerup', end, { signal });
    viewport.addEventListener('pointercancel', end, { signal });
    viewport.addEventListener('pointerleave', end, { signal });
    const resize = new ResizeObserver(render);
    resize.observe(viewport);
    signal.addEventListener(
        'abort',
        () => {
            resize.disconnect();
            fit();
        },
        { once: true }
    );
    fit();

    return { isNavigating: () => navigation, fit, zoomIn: () => zoom(ZOOM_STEP), zoomOut: () => zoom(1 / ZOOM_STEP) };
};

export { mountMaskViewport };
