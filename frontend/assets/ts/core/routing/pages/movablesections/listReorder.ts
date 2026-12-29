/* SoAI - Shared routing movable collapsed-list reordering [frontend/assets/ts/core/routing/pages/movablesections/listReorder.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { measureLayoutBox, measurePaintedTranslate } from '@core/layout/elementGeometry.ts';
import { resolveMovableSectionElement } from '@core/routing/pages/movablesections/grid.ts';
import { buildSequentialLayout } from '@core/routing/pages/movablesections/normalization.ts';
import type { MovableListSlot, MovableListSnapshot, MovableSectionId, MovableSectionLayoutContext } from '@core/routing/pages/movablesections/types.ts';
import type { GridPosition } from '@core/routing/pages/pagetypes/public.ts';
import type { GridAnimator } from '@core/ui/GridAnimator.ts';

const captureMovableListSnapshot = <TSectionId extends MovableSectionId>(context: MovableSectionLayoutContext<TSectionId>, source: ReadonlyMap<TSectionId, GridPosition>, draggedId: TSectionId): MovableListSnapshot<TSectionId> | null => {
    const grid = context.gridElement;
    if (!grid) return null;
    const gridTop = measureLayoutBox(grid).top;
    const ordered = Array.from(source.entries()).sort(([, first], [, second]): number => first.y - second.y);
    const slots: Array<MovableListSlot<TSectionId>> = [];
    for (const [id] of ordered) {
        const section = resolveMovableSectionElement(grid, context.config.sectionIdAttribute, id);
        if (!section) continue;
        const box = measureLayoutBox(section);
        slots.push({ id, section, top: box.top - measurePaintedTranslate(section).y - gridTop, height: box.height });
    }
    const from = slots.findIndex((slot): boolean => slot.id === draggedId);
    if (from < 0) return null;
    return { slots, gap: context.metrics?.rowGap ?? 0, from, target: from };
};

const resolveMovableListTarget = <TSectionId extends MovableSectionId>(snapshot: MovableListSnapshot<TSectionId>, draggedCenter: number): number => {
    let target = 0;
    snapshot.slots.forEach((slot, index): void => {
        if (index !== snapshot.from && slot.top + slot.height / 2 < draggedCenter) target += 1;
    });
    return target;
};

const previewMovableListTarget = <TSectionId extends MovableSectionId>(animator: GridAnimator, snapshot: MovableListSnapshot<TSectionId>, target: number): void => {
    const dragged = snapshot.slots[snapshot.from];
    if (!dragged) return;
    const shift = dragged.height + snapshot.gap;
    snapshot.slots.forEach((slot, index): void => {
        if (index === snapshot.from) return;
        const delta = snapshot.from < target ? (index > snapshot.from && index <= target ? -shift : 0) : index >= target && index < snapshot.from ? shift : 0;
        if (delta === 0) animator.clearElementDisplacement(slot.section);
        else animator.displaceElement(slot.section, 0, delta);
    });
};

const resolveMovableListLayout = <TSectionId extends MovableSectionId>(snapshot: MovableListSnapshot<TSectionId>, target: number, source: ReadonlyMap<TSectionId, GridPosition>): Map<TSectionId, GridPosition> => {
    const dragged = snapshot.slots[snapshot.from];
    const ids = snapshot.slots.flatMap((slot, index): TSectionId[] => (index === snapshot.from ? [] : [slot.id]));
    if (dragged) ids.splice(target, 0, dragged.id);
    return buildSequentialLayout(new Map(ids.map((id, index): [TSectionId, GridPosition] => [id, { x: 0, y: index, width: 1, height: source.get(id)?.height ?? 1 }])));
};

export { captureMovableListSnapshot, previewMovableListTarget, resolveMovableListLayout, resolveMovableListTarget };
