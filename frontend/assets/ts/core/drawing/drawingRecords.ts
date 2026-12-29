/* SoAI - Immutable drawing records and capacity outcomes [frontend/assets/ts/core/drawing/drawingRecords.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { UiFontId } from '@core/ui/fontCatalog.ts';

type DrawingPoint = Readonly<{ x: number; y: number }>;
type DrawingStrokeOperation<TTool extends string> = Readonly<{
    type: 'stroke';
    tool: TTool;
    color: string;
    width: number;
    points: readonly DrawingPoint[];
}>;
type DrawingShapeOperation<TShape extends string> = Readonly<{
    type: 'shape';
    shape: TShape;
    color: string;
    width: number;
    start: DrawingPoint;
    end: DrawingPoint;
}>;
type DrawingDrawOperation<TTool extends string, TShape extends string> = DrawingStrokeOperation<TTool> | DrawingShapeOperation<TShape>;
type DrawingTextColorRange = Readonly<{ start: number; end: number; color: string }>;
type DrawingText = Readonly<{ id: number; value: string; color: string; colorRanges?: readonly DrawingTextColorRange[]; font: UiFontId; size: number; x: number; y: number }>;

const sameDrawingText = (first: DrawingText, second: DrawingText): boolean => {
    if (first.id !== second.id || first.value !== second.value || first.color !== second.color || first.font !== second.font || first.size !== second.size || first.x !== second.x || first.y !== second.y) return false;
    const ranges = first.colorRanges ?? [];
    const other = second.colorRanges ?? [];
    return ranges.length === other.length && ranges.every(({ start, end, color }, index) => start === other[index]?.start && end === other[index]?.end && color === other[index]?.color);
};

const drawingTextColorAt = (text: DrawingText, offset: number): string => text.colorRanges?.find(({ start, end }) => start <= offset && offset < end)?.color ?? text.color;

const appendColorRange = (ranges: DrawingTextColorRange[], range: DrawingTextColorRange): void => {
    const previous = ranges.at(-1);
    if (previous?.end === range.start && previous.color === range.color) ranges[ranges.length - 1] = { ...previous, end: range.end };
    else ranges.push(range);
};

const recolorDrawingText = (text: DrawingText, color: string, start: number, end: number): DrawingText => {
    if (start === end || (start === 0 && end === text.value.length)) return { ...text, color, colorRanges: [] };
    const before: DrawingTextColorRange[] = [];
    const after: DrawingTextColorRange[] = [];
    for (const range of text.colorRanges ?? []) {
        if (range.start < start) before.push({ ...range, end: Math.min(start, range.end) });
        if (range.end > end) after.push({ ...range, start: Math.max(end, range.start) });
    }
    if (color !== text.color) appendColorRange(before, { start, end, color });
    for (const range of after) appendColorRange(before, range);
    return { ...text, colorRanges: before };
};

const replaceDrawingTextValue = (text: DrawingText, value: string, caret: number): DrawingText => {
    if (text.value === value) return text;
    const ranges = text.colorRanges;
    if (!ranges?.length) return { ...text, value };
    const delta = value.length - text.value.length;
    const previousCaret = caret - delta;
    let oldEnd = text.value.length;
    let newEnd = value.length;
    if (previousCaret >= 0 && previousCaret <= oldEnd && text.value.slice(previousCaret) === value.slice(caret)) {
        oldEnd = previousCaret;
        newEnd = caret;
    } else {
        while (oldEnd > 0 && newEnd > 0 && text.value[oldEnd - 1] === value[newEnd - 1]) {
            oldEnd -= 1;
            newEnd -= 1;
        }
    }
    let start = 0;
    while (start < oldEnd && start < newEnd && text.value[start] === value[start]) start += 1;
    const followingColor = drawingTextColorAt(text, start);
    const insertedColor = start < oldEnd || start === 0 ? followingColor : drawingTextColorAt(text, start - 1);
    const retained: DrawingTextColorRange[] = [];
    for (const range of ranges) {
        const end = Math.min(start, range.end);
        if (range.start < end) appendColorRange(retained, { ...range, end });
        const remaining = Math.max(oldEnd, range.start);
        if (remaining < range.end) appendColorRange(retained, { start: remaining + delta, end: range.end + delta, color: range.color });
    }
    const updated = { ...text, value, colorRanges: retained };
    return start < newEnd && insertedColor !== text.color ? recolorDrawingText(updated, insertedColor, start, newEnd) : updated;
};
type DrawingLayerEntry<TTool extends string, TShape extends string> = DrawingText | DrawingDrawOperation<TTool, TShape>;
type DrawingScene<TTool extends string, TShape extends string> = Readonly<{ entries: readonly DrawingLayerEntry<TTool, TShape>[]; draftText: DrawingText | null }>;
const isDrawingText = (entry: DrawingLayerEntry<string, string>): entry is DrawingText => !('type' in entry);
type DrawingTextOperation = Readonly<{ type: 'text'; id: number; text: DrawingText | null }>;
type DrawingOperation<TTool extends string, TShape extends string> = DrawingDrawOperation<TTool, TShape> | DrawingTextOperation | Readonly<{ type: 'clear' }>;
type DrawingLimits = Readonly<{ retainedOperations: number; retainedPoints: number; gesturePoints: number }>;
type DrawingCapacityResult = Readonly<{ type: 'available' }> | Readonly<{ type: 'capacity-rejected'; limit: keyof DrawingLimits }>;
type DrawingMutationResult = Readonly<{ type: 'applied' }> | Readonly<{ type: 'no-op' }> | Extract<DrawingCapacityResult, { type: 'capacity-rejected' }>;

export type { DrawingCapacityResult, DrawingDrawOperation, DrawingLayerEntry, DrawingLimits, DrawingMutationResult, DrawingOperation, DrawingPoint, DrawingScene, DrawingShapeOperation, DrawingStrokeOperation, DrawingText };
export { drawingTextColorAt, isDrawingText, recolorDrawingText, replaceDrawingTextValue, sameDrawingText };
