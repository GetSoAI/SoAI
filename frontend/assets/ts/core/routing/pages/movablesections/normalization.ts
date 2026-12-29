/* SoAI - Shared routing normalization [frontend/assets/ts/core/routing/pages/movablesections/normalization.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { clampNumber } from '@core/primitives/clampNumber.ts';
import type { MovableSectionBlueprint, MovableSectionId } from '@core/routing/pages/movablesections/types.ts';
import type { GridPosition } from '@core/routing/pages/pagetypes/public.ts';
import type { JsonValue } from '@core/types/jsonValues.ts';
import { isObject } from '@core/typeGuards.ts';
import { readClampedRoundedIntegerOrFallbackValue } from '@core/types/numberCoercionReaders.ts';
import { findCompactedPosition, reserveCells } from '@core/ui/gridCollision.ts';

const parseGridPosition = (value: GridPosition | JsonValue | null | undefined, columns: number): GridPosition | null => {
    if (!isObject(value)) {
        return null;
    }
    const widthValue = 'width' in value ? value['width'] : null;
    const heightValue = 'height' in value ? value['height'] : null;
    const xValue = 'x' in value ? value['x'] : null;
    const yValue = 'y' in value ? value['y'] : null;
    const width = readClampedRoundedIntegerOrFallbackValue(widthValue, 1, 1, Math.max(1, columns));
    const height = readClampedRoundedIntegerOrFallbackValue(heightValue, 1, 1, undefined);
    const maxX = Math.max(0, columns - width);
    const xCoordinate = readClampedRoundedIntegerOrFallbackValue(xValue, 0, 0, maxX);
    const yCoordinate = readClampedRoundedIntegerOrFallbackValue(yValue, 0, 0, undefined);
    return { x: xCoordinate, y: yCoordinate, width, height };
};

const toStoredSectionsMap = <TSectionId extends MovableSectionId>(value: JsonValue | null | undefined, isSectionId: (candidate: string) => candidate is TSectionId): Map<TSectionId, GridPosition | JsonValue | null | undefined> | null => {
    if (!isObject(value)) {
        return null;
    }
    const entries: Array<[TSectionId, GridPosition | JsonValue | null | undefined]> = [];
    for (const [key, item] of Object.entries(value)) {
        if (isSectionId(key)) {
            entries.push([key, item]);
        }
    }
    return new Map(entries);
};

const buildSequentialLayout = <TSectionId extends MovableSectionId>(source: Map<TSectionId, GridPosition>): Map<TSectionId, GridPosition> => {
    const ordered = Array.from(source.entries()).sort(([, first], [, second]): number => (first.y !== second.y ? first.y - second.y : first.x - second.x));
    const sequential: Map<TSectionId, GridPosition> = new Map();
    let nextRow = 0;
    for (const [id, position] of ordered) {
        const height = Math.max(1, Math.round(position.height));
        sequential.set(id, { x: 0, y: nextRow, width: 1, height });
        nextRow += height;
    }
    return sequential;
};

const adaptLayoutForColumns = <TSectionId extends MovableSectionId>(source: Map<TSectionId, GridPosition>, targetColumns: number): Map<TSectionId, GridPosition> => {
    const ordered = Array.from(source.entries()).sort(([, first], [, second]): number => (first.y !== second.y ? first.y - second.y : first.x - second.x));
    const adapted: Map<TSectionId, GridPosition> = new Map();
    const occupied: Set<string> = new Set();
    for (const [id, position] of ordered) {
        const clampedWidth = clampNumber(Math.round(position.width), 1, targetColumns);
        const height = Math.max(1, Math.round(position.height));
        const maxX = Math.max(0, targetColumns - clampedWidth);
        const preferredX = clampNumber(Math.round(position.x), 0, maxX);
        const preferredY = Math.max(0, Math.round(position.y));
        const slot = findCompactedPosition(occupied, preferredX, preferredY, clampedWidth, height, targetColumns);
        adapted.set(id, { x: slot.x, y: slot.y, width: clampedWidth, height });
        reserveCells(occupied, slot.x, slot.y, clampedWidth, height);
    }
    return adapted;
};

const normalizeLayout = <TSectionId extends MovableSectionId>(stored: ReadonlyMap<TSectionId, GridPosition>, blueprints: ReadonlyMap<TSectionId, MovableSectionBlueprint>, columns: number): Map<TSectionId, GridPosition> => {
    const positions = new Map<TSectionId, GridPosition>(stored);
    for (const [id, blueprint] of blueprints.entries()) {
        if (positions.has(id)) continue;
        const layout = parseGridPosition(blueprint.layout, columns);
        if (!layout) {
            throw new Error(`Invalid movable layout blueprint for section "${id}"`);
        }
        positions.set(id, layout);
    }
    return positions;
};

const resolveDisplayLayout = <TSectionId extends MovableSectionId>(options: { positions: ReadonlyMap<TSectionId, GridPosition>; columnLayouts: ReadonlyMap<number, ReadonlyMap<TSectionId, GridPosition>>; visibleIds: readonly TSectionId[]; columns: number; desktopColumns: number; collapsed: boolean }): Map<TSectionId, GridPosition> => {
    const desktop = compactLayoutEntries(
        options.visibleIds.flatMap((id): Array<[TSectionId, GridPosition]> => {
            const position = options.positions.get(id);
            return position ? [[id, position]] : [];
        }),
        options.desktopColumns
    );
    if (options.columns === options.desktopColumns && !options.collapsed) {
        return desktop;
    }
    const stored = options.columnLayouts.get(options.columns);
    if (options.collapsed) {
        const fallbackOrder = new Map(options.visibleIds.map((id, index): [TSectionId, number] => [id, index]));
        const sequence = options.visibleIds.map((id): [TSectionId, GridPosition] => {
            const height = desktop.get(id)?.height ?? 1;
            const storedPosition = stored?.get(id);
            return [id, storedPosition ? { ...storedPosition, height } : { x: 0, y: Number.MAX_SAFE_INTEGER, width: 1, height }];
        });
        const ordered = sequence.sort(([firstId, first], [secondId, second]): number => first.y - second.y || (fallbackOrder.get(firstId) ?? 0) - (fallbackOrder.get(secondId) ?? 0));
        return buildSequentialLayout(new Map(ordered.map(([id, position], index): [TSectionId, GridPosition] => [id, { ...position, y: index }])));
    }
    if (!stored) {
        return adaptLayoutForColumns(desktop, options.columns);
    }
    return compactLayoutEntries(
        Array.from(desktop.entries()).map(([id, position]): [TSectionId, GridPosition] => [id, stored.get(id) ?? position]),
        options.columns
    );
};

const movableLayoutsEqual = <TSectionId extends MovableSectionId>(left: ReadonlyMap<TSectionId, GridPosition>, right: ReadonlyMap<TSectionId, GridPosition>): boolean => {
    if (left.size !== right.size) return false;
    for (const [id, position] of left.entries()) {
        const other = right.get(id);
        if (!other || other.x !== position.x || other.y !== position.y || other.width !== position.width || other.height !== position.height) return false;
    }
    return true;
};

const compactLayout = <TSectionId extends MovableSectionId>(source: Map<TSectionId, GridPosition>, columns: number): Map<TSectionId, GridPosition> => {
    return compactLayoutEntries(Array.from(source.entries()), columns);
};

const resolveDraggedLayout = <TSectionId extends MovableSectionId>(source: Map<TSectionId, GridPosition>, draggedId: TSectionId, target: GridPosition, columns: number): Map<TSectionId, GridPosition> => {
    const occupied: Set<string> = new Set();
    const width = clampNumber(target.width, 1, columns);
    const dragged = { x: clampNumber(target.x, 0, Math.max(0, columns - width)), y: Math.max(0, target.y), width, height: target.height };
    reserveCells(occupied, dragged.x, dragged.y, dragged.width, dragged.height);
    const others = Array.from(source.entries()).filter(([id]): boolean => id !== draggedId);
    const displaced = compactLayoutEntries(others, columns, occupied);
    return compactLayoutEntries([[draggedId, dragged], ...displaced.entries()], columns);
};

const compactLayoutEntries = <TSectionId extends MovableSectionId>(entries: Array<[TSectionId, GridPosition]>, columns: number, occupied: Set<string> = new Set()): Map<TSectionId, GridPosition> => {
    const normalized: Map<TSectionId, GridPosition> = new Map();
    const ordered = entries.sort(([, first], [, second]): number => (first.y !== second.y ? first.y - second.y : first.x - second.x));
    for (const [id, raw] of ordered) {
        const width = readClampedRoundedIntegerOrFallbackValue(raw.width, 1, 1, columns);
        const height = readClampedRoundedIntegerOrFallbackValue(raw.height, 1, 1, undefined);
        const maxX = Math.max(0, columns - width);
        const startX = readClampedRoundedIntegerOrFallbackValue(raw.x, 0, 0, maxX);
        const startY = readClampedRoundedIntegerOrFallbackValue(raw.y, 0, 0, undefined);
        const slot = findCompactedPosition(occupied, startX, startY, width, height, columns);
        normalized.set(id, { x: slot.x, y: slot.y, width, height });
        reserveCells(occupied, slot.x, slot.y, width, height);
    }
    return normalized;
};

export { buildSequentialLayout, compactLayout, movableLayoutsEqual, normalizeLayout, parseGridPosition, resolveDisplayLayout, resolveDraggedLayout, toStoredSectionsMap };
