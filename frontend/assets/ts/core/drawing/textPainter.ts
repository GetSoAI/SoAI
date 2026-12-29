/* SoAI - Canvas text layout shared by drawing preview and PNG export [frontend/assets/ts/core/drawing/textPainter.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { DrawingText } from '@core/drawing/drawingRecords.ts';
import { measureLayoutBox, measureLayoutRectangles } from '@core/layout/elementGeometry.ts';
import { hasRtlScriptLetters } from '@core/localization/public.ts';
import { clampNumber } from '@core/primitives/clampNumber.ts';

type DrawingTextExtent = Readonly<{ width: number; height: number; lineHeight: number }>;

const DRAWING_TEXT_MAX_SIZE = 512;

const linePaint = (context: CanvasRenderingContext2D, text: DrawingText, line: string, offset: number, width: number): string | CanvasGradient => {
    const end = offset + line.length;
    const colors = text.colorRanges?.filter((range) => range.start < end && range.end > offset);
    if (!colors?.length || width <= 0) return text.color;
    const first = colors[0];
    if (first && first.start <= offset && first.end >= end) return first.color;
    const documentRef = context.canvas.ownerDocument;
    const measure = documentRef.createElement('span');
    measure.className = 'drawing-text-color-measure';
    measure.dir = context.direction;
    measure.style.font = context.font;
    const content = documentRef.createTextNode(line);
    measure.append(content);
    documentRef.body.append(measure);
    try {
        const bounds = measureLayoutBox(measure);
        if (bounds.width <= 0) return text.color;
        const range = documentRef.createRange();
        const rectangles = colors.flatMap(({ start, end: stop, color }) => {
            range.setStart(content, Math.max(0, start - offset));
            range.setEnd(content, Math.min(line.length, stop - offset));
            return measureLayoutRectangles(range).map(({ left, right }) => ({ left, right, color }));
        });
        rectangles.sort((firstBox, secondBox) => firstBox.left - secondBox.left);
        const gradient = context.createLinearGradient(text.x, 0, text.x + width, 0);
        const normalize = (position: number): number => clampNumber((position - bounds.left) / bounds.width, 0, 1);
        let previous = 0;
        for (const { left, right, color } of rectangles) {
            const start = Math.max(previous, normalize(left));
            const stop = normalize(right);
            if (stop <= start) continue;
            if (start > previous) {
                gradient.addColorStop(previous, text.color);
                gradient.addColorStop(start, text.color);
            }
            gradient.addColorStop(start, color);
            gradient.addColorStop(stop, color);
            previous = stop;
        }
        if (previous < 1) {
            gradient.addColorStop(previous, text.color);
            gradient.addColorStop(1, text.color);
        }
        return gradient;
    } finally {
        measure.remove();
    }
};

const layoutDrawingText = (context: CanvasRenderingContext2D, text: DrawingText, family: string, paint: boolean): DrawingTextExtent => {
    context.save();
    context.font = `${text.size}px ${family}`;
    context.textAlign = 'left';
    context.textBaseline = 'top';
    const lineHeight = text.size * 1.25;
    const lines = text.value.split('\n');
    let width = text.size;
    let offset = 0;
    for (const [index, line] of lines.entries()) {
        const firstLetter = line.match(/\p{L}/u)?.[0] ?? '';
        context.direction = hasRtlScriptLetters(firstLetter) ? 'rtl' : 'ltr';
        const lineWidth = context.measureText(line).width;
        width = Math.max(width, lineWidth);
        if (paint) {
            context.fillStyle = linePaint(context, text, line, offset, lineWidth);
            context.fillText(line, text.x, text.y + index * lineHeight);
        }
        offset += line.length + 1;
    }
    context.restore();
    return { width, height: lines.length * lineHeight, lineHeight };
};

export { DRAWING_TEXT_MAX_SIZE, layoutDrawingText };
export type { DrawingTextExtent };
