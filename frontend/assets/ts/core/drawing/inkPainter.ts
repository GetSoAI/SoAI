/* SoAI - Ink projection on a transparent layer [frontend/assets/ts/core/drawing/inkPainter.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { DRAWING_HIGHLIGHTER_TIP, requireDrawingTool, type DrawingInkOperation, type DrawingShape, type DrawingStroke } from '@core/drawing/drawingCatalog.ts';
import { isBrushStroke } from '@core/drawing/BrushProjection.ts';
import type { DrawingPoint } from '@core/drawing/drawingRecords.ts';

const traceStroke = (context: CanvasRenderingContext2D, first: DrawingPoint, points: readonly DrawingPoint[]): void => {
    context.moveTo(first.x, first.y);
    for (let index = 1; index < points.length - 1; index += 1) {
        const control = points[index];
        const next = points[index + 1];
        if (control === undefined || next === undefined) continue;
        context.quadraticCurveTo(control.x, control.y, (control.x + next.x) / 2, (control.y + next.y) / 2);
    }
    const last = points[points.length - 1];
    if (last !== undefined) context.lineTo(last.x, last.y);
};

const paintRoundStrokePass = (context: CanvasRenderingContext2D, width: number, dot: DrawingPoint | null): void => {
    if (dot === null) {
        context.lineWidth = width;
        context.stroke();
        return;
    }
    context.beginPath();
    context.arc(dot.x, dot.y, width / 2, 0, Math.PI * 2);
    context.fill();
};

const paintStroke = (context: CanvasRenderingContext2D, operation: DrawingStroke): void => {
    const { points, width, tool } = operation;
    const first = points[0];
    if (first === undefined) return;
    const dot = points.length === 1 ? first : null;
    if (dot === null) {
        context.beginPath();
        traceStroke(context, first, points);
    }
    if (tool === 'highlighter') {
        const { angle, aspectRatio } = DRAWING_HIGHLIGHTER_TIP;
        if (dot === null) {
            context.lineWidth = width;
            context.rotate(angle);
            context.scale(1, aspectRatio);
            context.stroke();
        } else {
            context.beginPath();
            context.ellipse(dot.x, dot.y, width / 2, (width * aspectRatio) / 2, angle, 0, Math.PI * 2);
            context.fill();
        }
    } else {
        paintRoundStrokePass(context, width, dot);
    }
};

const traceShape = (context: CanvasRenderingContext2D, operation: DrawingShape): void => {
    const { start, end } = operation;
    context.beginPath();
    if (operation.shape === 'line') {
        context.moveTo(start.x, start.y);
        context.lineTo(end.x, end.y);
    } else if (operation.shape === 'rectangle') {
        context.rect(Math.min(start.x, end.x), Math.min(start.y, end.y), Math.abs(end.x - start.x), Math.abs(end.y - start.y));
    } else {
        context.ellipse((start.x + end.x) / 2, (start.y + end.y) / 2, Math.abs(end.x - start.x) / 2, Math.abs(end.y - start.y) / 2, 0, 0, Math.PI * 2);
    }
    context.stroke();
};

const paintDrawingOperation = (context: CanvasRenderingContext2D, operation: DrawingInkOperation): void => {
    if (isBrushStroke(operation)) throw new Error('Color brush requires a committed ink projection');
    const tool = requireDrawingTool(operation.type === 'stroke' ? operation.tool : operation.shape);
    const color = operation.color;
    context.save();
    context.globalCompositeOperation = tool.type === 'eraser' ? 'destination-out' : 'source-over';
    context.globalAlpha = tool.opacity;
    context.strokeStyle = color;
    context.fillStyle = color;
    context.lineCap = 'round';
    context.lineJoin = 'round';
    if (operation.type === 'stroke') {
        paintStroke(context, operation);
    } else {
        context.lineWidth = operation.width;
        traceShape(context, operation);
    }
    context.restore();
};

export { paintDrawingOperation };
