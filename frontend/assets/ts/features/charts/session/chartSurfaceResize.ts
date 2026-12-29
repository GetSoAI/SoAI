/* SoAI - Chart surface pixel sizing [frontend/assets/ts/features/charts/session/chartSurfaceResize.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { measureLayoutBox } from '@core/layout/elementGeometry.ts';
import { getCancelAnimationFrame, getRequestAnimationFrame } from '@core/environment/public.ts';
import { resolveCanvasRenderPixelRatio } from '@core/layout/canvasGeometry.ts';
import type { CanvasDimensions } from '@features/charts/component/chartComponentTypes.ts';
import type { ChartSurfaceState } from '@features/charts/session/chartState.ts';

interface ChartSurfaceResizeCallbacks {
    afterResize(): void;
}

const resizeCanvasLayer = (canvas: HTMLCanvasElement | OffscreenCanvas | null, context: CanvasRenderingContext2D | OffscreenCanvasRenderingContext2D | null, { width, height, dpr }: CanvasDimensions, previousDpr: number): boolean => {
    if (!canvas) return false;
    const widthChanged = canvas.width !== width;
    const heightChanged = canvas.height !== height;
    if (widthChanged) canvas.width = width;
    if (heightChanged) canvas.height = height;
    if (!widthChanged && !heightChanged && dpr === previousDpr) return false;
    context?.setTransform(dpr, 0, 0, dpr, 0, 0);
    return true;
};

const sameDimensions = (previous: CanvasDimensions, next: CanvasDimensions): boolean => previous.width === next.width && previous.height === next.height && previous.dpr === next.dpr;

const resizeChartSurface = (surface: ChartSurfaceState, callbacks: ChartSurfaceResizeCallbacks, retry: () => void): boolean => {
    const bounds = measureLayoutBox(surface.element);
    const width = Math.max(0, bounds.width);
    const height = Math.max(0, bounds.height);
    if (width === 0 || height === 0) {
        if (surface.pendingResizeFrame === null) {
            surface.pendingResizeFrame = getRequestAnimationFrame()(() => {
                surface.pendingResizeFrame = null;
                const nextBounds = measureLayoutBox(surface.element);
                if (Math.max(0, nextBounds.width) > 0 && Math.max(0, nextBounds.height) > 0) retry();
            });
        }
        return false;
    }
    if (surface.pendingResizeFrame !== null) {
        getCancelAnimationFrame()(surface.pendingResizeFrame);
        surface.pendingResizeFrame = null;
    }
    const renderPixelRatio = resolveCanvasRenderPixelRatio(surface.element);
    const maxDimension = 16384;
    const scaledWidth = Math.min(Math.round(width * renderPixelRatio), maxDimension);
    const scaledHeight = Math.min(Math.round(height * renderPixelRatio), maxDimension);
    const interactionBounds = surface.canvasLayers.interaction ? measureLayoutBox(surface.canvasLayers.interaction) : null;
    const interactionWidth = Math.min(Math.round(Math.max(0, interactionBounds?.width ?? width) * renderPixelRatio), maxDimension);
    const interactionHeight = Math.min(Math.round(Math.max(0, interactionBounds?.height ?? height) * renderPixelRatio), maxDimension);
    const dimensions = { width: scaledWidth, height: scaledHeight, dpr: renderPixelRatio };
    const interactionDimensions = { width: interactionWidth, height: interactionHeight, dpr: renderPixelRatio };
    const { canvasLayers, contexts } = surface;
    const previousDpr = surface.canvasDimensions.dpr;
    const staticResized = resizeCanvasLayer(canvasLayers.static, contexts.static, dimensions, previousDpr);
    const dataResized = resizeCanvasLayer(canvasLayers.data, contexts.data, dimensions, previousDpr);
    const offscreenResized = resizeCanvasLayer(surface.offscreenCanvas, surface.offscreenContext, dimensions, previousDpr);
    const interactionResized = resizeCanvasLayer(canvasLayers.interaction, contexts.interaction, interactionDimensions, surface.interactionCanvasDimensions.dpr);
    if (!staticResized && !dataResized && !offscreenResized && !interactionResized && sameDimensions(surface.canvasDimensions, dimensions) && sameDimensions(surface.interactionCanvasDimensions, interactionDimensions)) return false;
    surface.canvasDimensions = dimensions;
    surface.interactionCanvasDimensions = interactionDimensions;
    callbacks.afterResize();
    return true;
};

export { resizeChartSurface };
export type { ChartSurfaceResizeCallbacks };
