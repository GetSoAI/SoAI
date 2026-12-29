/* SoAI - Shared movable section drop indicator [frontend/assets/ts/core/routing/pages/movablesections/dropIndicator.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { finishPresenceAnimations, insertWithPresence, removeWithPresence } from '@core/animations/presence/public.ts';
import { glideReorderTarget } from '@core/animations/reorderMotion.ts';
import { dom } from '@core/dom/dom.ts';
import { requireDocument } from '@core/environment/public.ts';
import type { GridPosition } from '@core/routing/pages/pagetypes/public.ts';

interface MovableDropIndicator {
    readonly element: HTMLElement;
    position: GridPosition;
}

type ApplyGridPosition = (element: Element, position: GridPosition) => void;

const MOVABLE_DROP_INDICATOR_CLASS = 'movable-section-drop-indicator';
const INDICATOR_AT_REST = Object.freeze({ x: 0, y: 0 });

const showMovableDropIndicator = (grid: HTMLElement, position: GridPosition, applyGridPosition: ApplyGridPosition): MovableDropIndicator => {
    const element = requireDocument().createElement('div');
    element.className = MOVABLE_DROP_INDICATOR_CLASS;
    element.setAttribute('aria-hidden', 'true');
    element.setAttribute('data-presence-visual-only', '');
    applyGridPosition(element, position);
    insertWithPresence(grid, element, grid.firstChild);
    return { element, position: { ...position } };
};

const moveMovableDropIndicator = (indicator: MovableDropIndicator, position: GridPosition, applyGridPosition: ApplyGridPosition): void => {
    const current = indicator.position;
    if (current.x === position.x && current.y === position.y && current.width === position.width && current.height === position.height) return;
    const { element } = indicator;
    const left = element.offsetLeft;
    const top = element.offsetTop;
    applyGridPosition(element, position);
    indicator.position = { ...position };
    glideReorderTarget(element, INDICATOR_AT_REST, { x: left - element.offsetLeft, y: top - element.offsetTop });
};

const hideMovableDropIndicator = (indicator: MovableDropIndicator): void => {
    removeWithPresence(indicator.element);
};

const finishMovableDropIndicators = (grid: HTMLElement): void => {
    for (const indicator of dom.resolveAll(`.${MOVABLE_DROP_INDICATOR_CLASS}`, grid)) finishPresenceAnimations(indicator);
};

export { finishMovableDropIndicators, hideMovableDropIndicator, moveMovableDropIndicator, showMovableDropIndicator };
export type { MovableDropIndicator };
