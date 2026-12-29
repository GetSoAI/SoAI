/* SoAI - Source pixel geometry for drawing surfaces [frontend/assets/ts/core/drawing/sourceGeometry.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { measureViewportBox, measureViewportPoint, type GeometryBox } from '@core/layout/elementGeometry.ts';
import { clampNumber } from '@core/primitives/clampNumber.ts';
import { isPositiveInteger } from '@core/typeGuards.ts';
import type { DrawingTextExtent } from '@core/drawing/textPainter.ts';
import type { DrawingPoint, DrawingText } from '@core/drawing/drawingRecords.ts';
import type { DrawingSurfaceLimits } from '@core/drawing/editorContracts.ts';

const fitsDrawingSurface = (width: number, height: number, limits: DrawingSurfaceLimits): boolean => isPositiveInteger(width) && isPositiveInteger(height) && width <= limits.side && height <= limits.side && width * height <= limits.pixels;

const sourceCoordinatesFromPointer = (canvas: HTMLCanvasElement, event: PointerEvent, box: GeometryBox = measureViewportBox(canvas)): DrawingPoint => {
    const point = measureViewportPoint(event);
    const { width, height } = canvas;
    return {
        x: box.width > 0 ? ((point.x - box.left) / box.width) * width : 0,
        y: box.height > 0 ? ((point.y - box.top) / box.height) * height : 0
    };
};

const sourcePointFromPointer = (canvas: HTMLCanvasElement, event: PointerEvent, box?: GeometryBox): DrawingPoint => {
    const point = sourceCoordinatesFromPointer(canvas, event, box);
    return { x: clampNumber(point.x, 0, canvas.width), y: clampNumber(point.y, 0, canvas.height) };
};

const visibleDrawingOrigin = (canvas: HTMLCanvasElement, viewport: HTMLElement, after?: Readonly<DrawingPoint & { height: number; lineHeight: number; handlesViewportHeight: number }>): DrawingPoint => {
    const box = measureViewportBox(canvas);
    const clip = measureViewportBox(viewport);
    const origin = (start: number, end: number, clipStart: number, clipEnd: number, extent: number): number => {
        if (end <= start) return extent / 3;
        const first = Math.max(start, clipStart);
        const last = Math.min(end, clipEnd);
        const point = first < last ? first + (last - first) / 3 : (start + end) / 2;
        return clampNumber(((point - start) / (end - start)) * extent, 0, extent - 1);
    };
    const placement = {
        x: origin(box.left, box.right, clip.left, clip.right, canvas.width),
        y: origin(box.top, box.bottom, clip.top, clip.bottom, canvas.height)
    };
    if (!after || box.width <= 0 || box.height <= 0) return placement;
    const visibleTop = Math.max(0, ((clip.top - box.top) / box.height) * canvas.height);
    const visibleBottom = Math.min(canvas.height, ((clip.bottom - box.top) / box.height) * canvas.height);
    const gap = Math.max(after.lineHeight / 3, (after.handlesViewportHeight * canvas.height) / box.height);
    const below = after.y + after.height + gap;
    const above = after.y - after.lineHeight - gap;
    const nextX = after.x >= ((clip.left - box.left) / box.width) * canvas.width && after.x < ((clip.right - box.left) / box.width) * canvas.width ? after.x : placement.x;
    if (below >= visibleTop && below + after.lineHeight <= visibleBottom) return { x: nextX, y: below };
    if (above >= visibleTop && above + after.lineHeight <= visibleBottom) return { x: nextX, y: above };
    return placement;
};

const hitDrawingText = (entries: readonly DrawingText[], point: DrawingPoint, measure: (text: DrawingText) => DrawingTextExtent): DrawingText | undefined =>
    entries.findLast((text) => {
        const { width, height } = measure(text);
        return point.x >= text.x && point.x <= text.x + width && point.y >= text.y && point.y <= text.y + height;
    });

export { hitDrawingText, fitsDrawingSurface, sourceCoordinatesFromPointer, sourcePointFromPointer, visibleDrawingOrigin };
