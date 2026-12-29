/* SoAI - Charts feature layers [frontend/assets/ts/features/charts/rendering/layers.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { monotonicMs } from '@core/time/clock.ts';
import { computeAxisCache, drawAxes, drawGrid } from '@features/charts/rendering/axes.ts';
import type { ChartRenderingScene } from '@features/charts/rendering/chartRenderingHost.ts';
import { clipToPlotArea, drawChartFrame, resolvePlotBackground } from '@features/charts/rendering/frame.ts';
import { drawCrosshair, drawLegend } from '@features/charts/rendering/overlays.ts';
import { drawHistoryPreview } from '@features/charts/rendering/preview/historyPreview.ts';
import { drawChartData } from '@features/charts/rendering/series/service.ts';
import { renderChartDataState } from '@features/charts/rendering/stateRenderer.ts';
import { getChartCornerRadii } from '@features/charts/rendering/primitives.ts';

interface StaticLayerFrame {
    signature: string;
    context: CanvasRenderingContext2D | OffscreenCanvasRenderingContext2D;
    targetContext: CanvasRenderingContext2D | null;
}

const staticFrames = new WeakMap<ChartRenderingScene, StaticLayerFrame>();

const renderStaticLayer = (scene: ChartRenderingScene, reuseUnchanged = false): void => {
    const { width, height } = scene.geometry.getCanvasSize();
    if (!width || !height) return;

    const context = scene.surface.offscreenContext || scene.surface.contexts['static'];
    if (!context) return;
    const usingOffscreen = context === scene.surface.offscreenContext && scene.surface.offscreenCanvas;
    const targetContext = scene.surface.contexts.static;
    const baseBg = scene.buffers.resolveCanvasBaseBackground() ?? scene.surface.canvasBaseBackground;
    const dims = scene.geometry.getChartDimensions();
    const geometry = scene.geometry.getRenderGeometry(dims);
    const axis = computeAxisCache(scene, context, dims, geometry);
    const element = scene.state.element;
    const signature = JSON.stringify([width, height, dims, baseBg, resolvePlotBackground(scene), scene.geometry.getThemeStyles(), scene.state.chartOptions.colors, scene.geometry.getCssPixelSize?.(1) ?? 1, element ? getChartCornerRadii(element) : null, axis.xTicks.map((tick) => tick.x), axis.yTicks.map((tick) => tick.y)]);
    const previous = staticFrames.get(scene);
    if (reuseUnchanged && previous?.signature === signature && previous.context === context && previous.targetContext === targetContext) return;
    staticFrames.delete(scene);
    context.clearRect(0, 0, width, height);
    if (baseBg) {
        context.save();
        context.fillStyle = baseBg;
        context.fillRect(0, 0, width, height);
        context.restore();
    }

    if (dims.chartWidth > 0 && dims.chartHeight > 0) {
        context.save();
        const area = clipToPlotArea(scene, context, dims);
        context.fillStyle = resolvePlotBackground(scene);
        context.fillRect(area.x, area.y, area.width, area.height);
        drawGrid(scene, context, dims, geometry);
        context.restore();
    } else {
        drawGrid(scene, context, dims, geometry);
    }

    if (usingOffscreen && scene.surface.offscreenCanvas && scene.surface.offscreenCanvas.width && scene.surface.offscreenCanvas.height && scene.surface.contexts.static) {
        const targetContext = scene.surface.contexts.static;
        targetContext.clearRect(0, 0, width, height);
        targetContext.drawImage(scene.surface.offscreenCanvas, 0, 0, width, height);
    }
    staticFrames.set(scene, { signature, context, targetContext });
};

const renderDataLayer = (scene: ChartRenderingScene): void => {
    const { data: context } = scene.surface.contexts;
    const { width, height } = scene.geometry.getCanvasSize();
    if (!context || !width || !height) return;
    context.clearRect(0, 0, width, height);

    if (renderChartDataState(scene, context, width, height)) {
        return;
    }
    const dims = scene.geometry.getChartDimensions();
    const geometry = scene.geometry.getRenderGeometry(dims);
    if (geometry) {
        drawChartData(scene, context, dims, geometry);
        drawHistoryPreview(scene, context, dims, geometry, scene.preview.frame(monotonicMs()));
    }
    drawAxes(scene, context, dims, geometry);
    drawChartFrame(scene, context);
    if (scene.state.chartOptions.enableCrosshair && scene.state.crosshair.visible) drawCrosshair(scene, context);
    drawLegend(scene, context);
};

const renderInteractionLayer = (scene: ChartRenderingScene): void => {
    const { interaction: context } = scene.surface.contexts;
    const { width, height } = scene.geometry.getCanvasSize();
    if (!context || !width || !height) return;
    context.clearRect(0, 0, width, height);
};

export { renderStaticLayer, renderDataLayer, renderInteractionLayer };
