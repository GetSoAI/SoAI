/* SoAI - Shared routing movable section visibility choreography [frontend/assets/ts/core/routing/pages/movablesections/sectionVisibility.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { setPresenceHidden } from '@core/animations/presence/public.ts';
import { dom } from '@core/dom/dom.ts';
import type { MovableSectionId } from '@core/routing/pages/movablesections/types.ts';
import type { GridPosition } from '@core/routing/pages/pagetypes/public.ts';
import type { GridAnimator } from '@core/ui/GridAnimator.ts';

const MOVABLE_LAYOUT_HIDE_CONTROL = 'movable-layout-hide';
const MOVABLE_LAYOUT_HIDE_SELECTOR = `[data-section-control="${MOVABLE_LAYOUT_HIDE_CONTROL}"]`;

interface MovableSectionVisibilityTarget<TSectionId extends MovableSectionId> {
    gridAnimator: GridAnimator | null;
    getDisplayLayout: () => Map<TSectionId, GridPosition>;
    applyLayout: (layout: Map<TSectionId, GridPosition>) => void;
}

const settleMovableLayout = <TSectionId extends MovableSectionId>(target: MovableSectionVisibilityTarget<TSectionId>, commit: () => void): void => {
    if (target.gridAnimator) target.gridAnimator.settleLayout(commit);
    else commit();
};

const presentMovableSectionVisibility = <TSectionId extends MovableSectionId>(target: MovableSectionVisibilityTarget<TSectionId>, section: HTMLElement, visible: boolean): void => {
    setPresenceHidden(section, !visible, {
        wrap: (change: () => void): void =>
            settleMovableLayout(target, (): void => {
                target.applyLayout(target.getDisplayLayout());
                change();
            })
    });
};

const resolveMovableHideButton = (section: HTMLElement): HTMLElement | null => {
    const button = dom.resolve(MOVABLE_LAYOUT_HIDE_SELECTOR, section);
    return button instanceof HTMLElement ? button : null;
};

export { MOVABLE_LAYOUT_HIDE_CONTROL, MOVABLE_LAYOUT_HIDE_SELECTOR, presentMovableSectionVisibility, resolveMovableHideButton, settleMovableLayout };
