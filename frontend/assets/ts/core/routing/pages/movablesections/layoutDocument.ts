/* SoAI - Shared routing movable layout persisted document [frontend/assets/ts/core/routing/pages/movablesections/layoutDocument.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { parseGridPosition, toStoredSectionsMap } from '@core/routing/pages/movablesections/normalization.ts';
import type { MovableSectionId } from '@core/routing/pages/movablesections/types.ts';
import type { GridPosition } from '@core/routing/pages/pagetypes/public.ts';
import { isFiniteInteger, isNumber } from '@core/typeGuards.ts';
import { isJsonObject, type JsonObject, type JsonValue } from '@core/types/jsonValues.ts';

const MOVABLE_LAYOUT_DOCUMENT_VERSION = 2;

interface MovableLayoutDocument<TSectionId extends MovableSectionId> {
    supported: boolean;
    sections: Map<TSectionId, GridPosition>;
    columnLayouts: Map<number, Map<TSectionId, GridPosition>>;
}

const readGridPositions = <TSectionId extends MovableSectionId>(value: JsonValue | null | undefined, isSectionId: (candidate: string) => candidate is TSectionId, columns: number): Map<TSectionId, GridPosition> => {
    const positions = new Map<TSectionId, GridPosition>();
    for (const [id, raw] of toStoredSectionsMap(value, isSectionId) ?? []) {
        const position = parseGridPosition(raw, columns);
        if (position) positions.set(id, position);
    }
    return positions;
};

const readMovableLayoutDocument = <TSectionId extends MovableSectionId>(value: JsonValue | null | undefined, isSectionId: (candidate: string) => candidate is TSectionId, desktopColumns: number): MovableLayoutDocument<TSectionId> => {
    const document: MovableLayoutDocument<TSectionId> = { supported: true, sections: new Map(), columnLayouts: new Map() };
    if (!isJsonObject(value)) return document;
    const version = value['version'];
    if (isNumber(version) && version > MOVABLE_LAYOUT_DOCUMENT_VERSION) return { ...document, supported: false };
    document.sections = readGridPositions(value['sections'], isSectionId, desktopColumns);
    const columnLayouts = value['columns'];
    if (!isJsonObject(columnLayouts)) return document;
    for (const [key, layout] of Object.entries(columnLayouts)) {
        const columns = Number(key);
        if (!isFiniteInteger(columns) || columns < 1 || columns >= desktopColumns || String(columns) !== key) continue;
        const positions = readGridPositions(layout, isSectionId, columns);
        if (positions.size > 0) document.columnLayouts.set(columns, positions);
    }
    return document;
};

const writeGridPositions = <TSectionId extends MovableSectionId>(positions: ReadonlyMap<TSectionId, GridPosition>): JsonObject => {
    const sections: JsonObject = {};
    for (const [id, position] of positions.entries()) {
        sections[id] = { x: position.x, y: position.y, width: position.width, height: position.height };
    }
    return sections;
};

const writeMovableLayoutDocument = <TSectionId extends MovableSectionId>(sections: ReadonlyMap<TSectionId, GridPosition>, columnLayouts: ReadonlyMap<number, ReadonlyMap<TSectionId, GridPosition>>): JsonObject => {
    const columns: JsonObject = {};
    for (const [count, positions] of columnLayouts.entries()) {
        columns[String(count)] = writeGridPositions(positions);
    }
    return { version: MOVABLE_LAYOUT_DOCUMENT_VERSION, sections: writeGridPositions(sections), columns };
};

const readMovableHiddenSectionIds = <TSectionId extends MovableSectionId>(stored: readonly string[], sectionIds: readonly TSectionId[], fixedSectionIds: ReadonlySet<TSectionId>): Set<TSectionId> => {
    const storedIds = new Set(stored);
    const hidden = new Set(sectionIds.filter((id): boolean => storedIds.has(id) && !fixedSectionIds.has(id)));
    const [firstId] = sectionIds;
    if (firstId !== undefined && hidden.size === sectionIds.length) hidden.delete(firstId);
    return hidden;
};

const writeMovableHiddenSectionIds = <TSectionId extends MovableSectionId>(stored: readonly string[], sectionIds: readonly TSectionId[], hidden: ReadonlySet<TSectionId>): string[] => {
    const knownIds = new Set<string>(sectionIds);
    return [...stored.filter((id): boolean => !knownIds.has(id)), ...sectionIds.filter((id): boolean => hidden.has(id))];
};

export { readMovableHiddenSectionIds, readMovableLayoutDocument, writeMovableHiddenSectionIds, writeMovableLayoutDocument };
