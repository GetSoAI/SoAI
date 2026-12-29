/* SoAI - Bounded immutable drawing history [frontend/assets/ts/core/drawing/DrawingDocument.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isFiniteNumber, isNonNegativeInteger, isPositiveInteger } from '@core/typeGuards.ts';
import { normalizeDrawingColor } from '@core/drawing/drawingCatalog.ts';
import { isDrawingText, sameDrawingText, type DrawingCapacityResult, type DrawingDrawOperation, type DrawingLayerEntry, type DrawingLimits, type DrawingMutationResult, type DrawingOperation, type DrawingPoint, type DrawingScene, type DrawingText } from '@core/drawing/drawingRecords.ts';

const requirePoint = (point: DrawingPoint): void => {
    if (!isFiniteNumber(point.x) || !isFiniteNumber(point.y)) throw new Error('Drawing geometry must be finite');
};

const operationPoints = <TTool extends string, TShape extends string>(operation: DrawingOperation<TTool, TShape>): number => (operation.type === 'clear' || operation.type === 'text' ? 0 : operation.type === 'shape' ? 2 : operation.points.length);

const DRAWING_TEXT_MAX_LENGTH = 2048;

class DrawingDocument<TTool extends string, TShape extends string> {
    readonly #limits: DrawingLimits;
    readonly #applied: DrawingOperation<TTool, TShape>[] = [];
    readonly #undone: DrawingOperation<TTool, TShape>[] = [];
    #appliedPoints = 0;
    #undonePoints = 0;

    constructor(limits: DrawingLimits) {
        if (!isPositiveInteger(limits.retainedOperations) || !isPositiveInteger(limits.retainedPoints) || !isPositiveInteger(limits.gesturePoints)) throw new Error('Drawing limits must be positive integers');
        this.#limits = Object.freeze({ ...limits });
    }

    capacity(points: number, type: DrawingOperation<TTool, TShape>['type']): DrawingCapacityResult {
        if (!isNonNegativeInteger(points)) throw new Error('Drawing point count must be a nonnegative integer');
        if (type === 'stroke' && points > this.#limits.gesturePoints) return { type: 'capacity-rejected', limit: 'gesturePoints' };
        if (this.#applied.length + 1 > this.#limits.retainedOperations) return { type: 'capacity-rejected', limit: 'retainedOperations' };
        if (this.#appliedPoints + points > this.#limits.retainedPoints) return { type: 'capacity-rejected', limit: 'retainedPoints' };
        return { type: 'available' };
    }

    commit(operation: DrawingDrawOperation<TTool, TShape>): DrawingMutationResult {
        const count = operationPoints(operation);
        if (operation.type === 'stroke' && (count === 0 || (operation.tool === 'eraser' && !this.hasContent()))) return { type: 'no-op' };
        const capacity = this.capacity(count, operation.type);
        if (capacity.type === 'capacity-rejected') return capacity;
        if (!isFiniteNumber(operation.width) || operation.width <= 0) throw new Error('Drawing width must be positive and finite');
        if (operation.type === 'stroke') {
            for (const point of operation.points) requirePoint(point);
            this.#accept(Object.freeze({ ...operation, points: Object.freeze(operation.points.map((point) => Object.freeze({ ...point }))) }));
        } else {
            requirePoint(operation.start);
            requirePoint(operation.end);
            this.#accept(Object.freeze({ ...operation, start: Object.freeze({ ...operation.start }), end: Object.freeze({ ...operation.end }) }));
        }
        return { type: 'applied' };
    }

    commitText(id: number, text: DrawingText | null): DrawingMutationResult {
        if (!isPositiveInteger(id)) throw new Error('Drawing text must have a positive identity');
        const previous = this.visibleText().find((entry) => entry.id === id);
        if (text === null) {
            if (previous === undefined) return { type: 'no-op' };
        } else {
            requirePoint(text);
            if (text.id !== id || !isFiniteNumber(text.size) || text.size <= 0 || text.value.length > DRAWING_TEXT_MAX_LENGTH || !text.value.trim()) throw new Error('Invalid drawing text');
            let previousEnd = 0;
            for (const range of text.colorRanges ?? []) {
                if (!isNonNegativeInteger(range.start) || !isPositiveInteger(range.end) || range.start < previousEnd || range.start >= range.end || range.end > text.value.length || normalizeDrawingColor(range.color) !== range.color) throw new Error('Invalid drawing text color range');
                previousEnd = range.end;
            }
            if (previous && sameDrawingText(previous, text)) return { type: 'no-op' };
        }
        const capacity = this.capacity(0, 'text');
        if (capacity.type === 'capacity-rejected') return capacity;
        const colorRanges = text?.colorRanges && Object.freeze(text.colorRanges.map((range) => Object.freeze({ ...range })));
        this.#accept(Object.freeze({ type: 'text', id, text: text === null ? null : Object.freeze({ ...text, ...(colorRanges && { colorRanges }) }) }));
        return { type: 'applied' };
    }

    visibleText(draft?: DrawingText): readonly DrawingText[] {
        const { entries, draftText } = this.visibleLayer(draft);
        const text = entries.filter(isDrawingText);
        if (draftText) text.push(draftText);
        return text;
    }

    visibleLayer(draft?: DrawingText): DrawingScene<TTool, TShape> {
        const entries: DrawingLayerEntry<TTool, TShape>[] = [];
        const resolvedText = new Set<number>();
        let draftText = draft?.value.trim() ? draft : null;
        for (let index = this.#applied.length - 1; index >= 0; index -= 1) {
            const operation = this.#applied[index];
            if (!operation || operation.type === 'clear') break;
            if (operation.type !== 'text') {
                entries.push(operation);
                continue;
            }
            if (resolvedText.has(operation.id)) continue;
            resolvedText.add(operation.id);
            if (operation.text === null) continue;
            if (draft?.id === operation.id) {
                if (!sameDrawingText(operation.text, draft)) continue;
                draftText = null;
            }
            entries.push(operation.text);
        }
        return { entries: Object.freeze(entries.reverse()), draftText };
    }

    clear(): DrawingMutationResult {
        if (!this.hasContent()) return { type: 'no-op' };
        const capacity = this.capacity(0, 'clear');
        if (capacity.type === 'capacity-rejected') return capacity;
        this.#accept(Object.freeze({ type: 'clear' }));
        return { type: 'applied' };
    }

    undo(): DrawingMutationResult {
        const operation = this.#applied.pop();
        if (operation === undefined) return { type: 'no-op' };
        this.#undone.push(operation);
        const points = operationPoints(operation);
        this.#appliedPoints -= points;
        this.#undonePoints += points;
        return { type: 'applied' };
    }

    redo(): DrawingMutationResult {
        const operation = this.#undone.pop();
        if (operation === undefined) return { type: 'no-op' };
        this.#applied.push(operation);
        const points = operationPoints(operation);
        this.#appliedPoints += points;
        this.#undonePoints -= points;
        return { type: 'applied' };
    }

    retainedUsage(): Readonly<{ operations: number; points: number }> {
        return Object.freeze({ operations: this.#applied.length + this.#undone.length, points: this.#appliedPoints + this.#undonePoints });
    }

    canUndo(): boolean {
        return this.#applied.length > 0;
    }
    canRedo(): boolean {
        return this.#undone.length > 0;
    }
    hasContent(excludingTextId?: number): boolean {
        for (let index = this.#applied.length - 1; index >= 0; index -= 1) {
            const operation = this.#applied[index];
            if (operation?.type === 'clear') break;
            if (operation?.type === 'stroke' || operation?.type === 'shape') return true;
        }
        return this.visibleText().some((text) => text.id !== excludingTextId);
    }

    visibleOperations(): readonly DrawingDrawOperation<TTool, TShape>[] {
        return Object.freeze(this.visibleLayer().entries.filter((entry): entry is DrawingDrawOperation<TTool, TShape> => !isDrawingText(entry)));
    }

    #accept(operation: DrawingOperation<TTool, TShape>): void {
        this.#applied.push(operation);
        this.#appliedPoints += operationPoints(operation);
        this.#undone.length = 0;
        this.#undonePoints = 0;
    }
}

export { DRAWING_TEXT_MAX_LENGTH, DrawingDocument };
