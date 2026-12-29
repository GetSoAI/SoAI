/* SoAI - Shared collection page card reveal [frontend/assets/ts/core/collectionpage/cardReveal.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { measureLayoutBox, measureVisualViewportBox } from '@core/layout/elementGeometry.ts';
import { isReducedAnimationScope } from '@core/animations/speed.ts';
import { dom } from '@core/dom/dom.ts';
import { signalAborted } from '@core/lifecycle/abortSignals.ts';
import { scheduleRequiredRender } from '@core/runtime/animationFrames.ts';

const COLLECTION_CARD_REVEAL_READY_CLASS = 'is-collection-card-reveal-ready';
const COLLECTION_CARD_ENTERING_CLASS = 'entering';
const COLLECTION_INITIAL_ENTRY_CLASS = 'is-initial-collection-entry';
const COLLECTION_CARD_HYDRATING_CLASS = 'is-hydrating';
const COLLECTION_CARD_ENTRANCE_HELD_CLASS = 'is-entrance-held';
const COLLECTION_CARD_REVEAL_CLASS_NAMES: ReadonlySet<string> = new Set([COLLECTION_CARD_ENTERING_CLASS, COLLECTION_INITIAL_ENTRY_CLASS, COLLECTION_CARD_ENTRANCE_HELD_CLASS]);
const COLLECTION_CARD_REVEAL_STYLE_PROPERTIES: ReadonlySet<string> = new Set(['--collection-enter-delay']);
const COLLECTION_CARD_ENTER_ANIMATION_NAME = 'card-enter';
const COLLECTION_CARD_REVEAL_LIMIT = 24;
const COLLECTION_CARD_REVEAL_STEP_MS = 18;
const COLLECTION_CARD_REVEAL_TARGET_SELECTOR = '.ui-collection-card, .model-card, .plugin-card, .prompt-card, .models-list-row, .plugins-list-row, .prompts-list-row, .os-network-device-list-row';

const requireCollectionRevealSection = (section: HTMLElement | null): HTMLElement => {
    if (!section) {
        throw new Error('Collection card reveal requires a page section');
    }
    return section;
};

const areCollectionCardRevealAnimationsDisabled = (scope: Document | Element): boolean => {
    return isReducedAnimationScope(scope);
};

const formatCollectionCardRevealDelay = (index: number, stepMs: number = COLLECTION_CARD_REVEAL_STEP_MS): string => `${index * stepMs}ms`;

const resolveCollectionCardRevealTargets = (node: HTMLElement): HTMLElement[] => {
    const view = node.ownerDocument.defaultView;
    if (view?.getComputedStyle(node).display !== 'contents') {
        return [node];
    }
    const cards = dom.resolveAll(COLLECTION_CARD_REVEAL_TARGET_SELECTOR, node).filter((element): element is HTMLElement => element instanceof HTMLElement);
    if (cards.length) {
        return cards;
    }
    throw new Error('Collection display-contents item requires explicit card reveal targets');
};

const collectionCardRevealCleanups = new WeakMap<HTMLElement, (event: Event) => void>();
const collectionCardEntranceHolds = new WeakMap<HTMLElement, symbol>();

const releaseCollectionCardEntranceHold = (node: HTMLElement, hold: symbol): void => {
    if (collectionCardEntranceHolds.get(node) !== hold) return;
    collectionCardEntranceHolds.delete(node);
    node.classList.remove(COLLECTION_CARD_ENTRANCE_HELD_CLASS);
};

const clearCollectionCardRevealTarget = (node: HTMLElement): void => {
    const cleanup = collectionCardRevealCleanups.get(node);
    if (cleanup !== undefined) {
        collectionCardRevealCleanups.delete(node);
        node.removeEventListener('animationend', cleanup);
        node.removeEventListener('animationcancel', cleanup);
    }
    collectionCardEntranceHolds.delete(node);
    node.classList.remove(COLLECTION_CARD_ENTERING_CLASS, COLLECTION_CARD_ENTRANCE_HELD_CLASS, COLLECTION_INITIAL_ENTRY_CLASS);
    node.style.removeProperty('--collection-enter-delay');
};

const canCollectionCardEnterAnimationReplay = (node: HTMLElement): boolean => {
    if (node.closest(`.${COLLECTION_CARD_REVEAL_READY_CLASS}`) === null) {
        return true;
    }
    const animationNames = node.ownerDocument.defaultView?.getComputedStyle(node).animationName ?? '';
    return animationNames.split(',').some((animationName) => animationName.trim() === COLLECTION_CARD_ENTER_ANIMATION_NAME);
};

const readCollectionCardRevealDelay = (node: HTMLElement): string | null => {
    for (const target of resolveCollectionCardRevealTargets(node)) {
        if (target.classList.contains(COLLECTION_CARD_ENTERING_CLASS)) {
            return target.style.getPropertyValue('--collection-enter-delay');
        }
    }
    return null;
};

const readStagedCollectionCardRevealDelay = (node: HTMLElement): string | null => {
    const section = node.closest('[data-section]');
    if (section === null || section.classList.contains(COLLECTION_CARD_REVEAL_READY_CLASS)) return null;
    return readCollectionCardRevealDelay(node);
};

const armCollectionCardRevealTarget = (node: HTMLElement, delay: string): void => {
    if (delay) {
        node.style.setProperty('--collection-enter-delay', delay);
    } else {
        node.style.removeProperty('--collection-enter-delay');
    }
    const section = node.closest('.ui-collection-grid, .ui-collection-list__table')?.closest('[data-section]');
    const initialEntry = section && !section.classList.contains(COLLECTION_CARD_REVEAL_READY_CLASS) && section.matches(':has(> .page-header-panel > .header-hit-area)');
    node.classList.toggle(COLLECTION_INITIAL_ENTRY_CLASS, Boolean(initialEntry));
    node.classList.add(COLLECTION_CARD_ENTERING_CLASS);
    if (collectionCardRevealCleanups.has(node)) {
        return;
    }
    const cleanup = (event: Event): void => {
        if (!(event instanceof AnimationEvent) || event.target !== node || event.animationName !== COLLECTION_CARD_ENTER_ANIMATION_NAME) {
            return;
        }
        if (event.type === 'animationcancel' && canCollectionCardEnterAnimationReplay(node)) {
            return;
        }
        clearCollectionCardRevealTarget(node);
    };
    collectionCardRevealCleanups.set(node, cleanup);
    node.addEventListener('animationend', cleanup);
    node.addEventListener('animationcancel', cleanup);
};

const armCollectionCardRevealTargets = (node: HTMLElement, delay: string): void => {
    for (const target of resolveCollectionCardRevealTargets(node)) {
        armCollectionCardRevealTarget(target, delay);
    }
};

const armCollectionCardRevealTargetsAtIndex = (node: HTMLElement, index: number, stepMs: number = COLLECTION_CARD_REVEAL_STEP_MS): void => {
    armCollectionCardRevealTargets(node, formatCollectionCardRevealDelay(index, stepMs));
};

const isCollectionCardRevealHydrating = (grid: HTMLElement): boolean => grid.classList.contains(COLLECTION_CARD_HYDRATING_CLASS);

const markCollectionCardRevealHydrating = (grid: HTMLElement): void => {
    grid.classList.add(COLLECTION_CARD_HYDRATING_CLASS);
};

const clearCollectionCardRevealHydrating = (grid: HTMLElement): void => {
    grid.classList.remove(COLLECTION_CARD_HYDRATING_CLASS);
};

const stageCollectionCardReveal = (section: HTMLElement | null, signal: AbortSignal | null): void => {
    if (signalAborted(signal)) {
        return;
    }
    requireCollectionRevealSection(section).classList.remove(COLLECTION_CARD_REVEAL_READY_CLASS);
};

const releaseCollectionCardReveal = (section: HTMLElement | null, signal: AbortSignal | null): void => {
    if (signalAborted(signal)) {
        return;
    }
    requireCollectionRevealSection(section).classList.add(COLLECTION_CARD_REVEAL_READY_CLASS);
};

const stageCollectionGridCardReveal = (section: HTMLElement | null, grid: HTMLElement, signal: AbortSignal | null): void => {
    stageCollectionCardReveal(section, signal);
    if (signalAborted(signal)) {
        return;
    }
    markCollectionCardRevealHydrating(grid);
    try {
        if (areCollectionCardRevealAnimationsDisabled(grid)) {
            return;
        }
        let index = 0;
        for (const child of Array.from(grid.children)) {
            if (index >= COLLECTION_CARD_REVEAL_LIMIT) {
                break;
            }
            if (!(child instanceof HTMLElement)) {
                continue;
            }
            armCollectionCardRevealTargetsAtIndex(child, index);
            index += 1;
        }
    } finally {
        clearCollectionCardRevealHydrating(grid);
    }
};

const armCollectionCardRevealTargetsForCommit = (nodes: readonly HTMLElement[]): void => {
    const document = nodes[0]?.ownerDocument;
    if (document === undefined || nodes.length === 0 || areCollectionCardRevealAnimationsDisabled(document)) return;
    const targetsByNode = nodes.map(resolveCollectionCardRevealTargets);
    const hold = Symbol('collection-card-entrance-hold');
    targetsByNode.forEach((targets, index) => {
        const delay = formatCollectionCardRevealDelay(index);
        targets.forEach((target) => {
            armCollectionCardRevealTarget(target, delay);
            collectionCardEntranceHolds.set(target, hold);
            target.classList.add(COLLECTION_CARD_ENTRANCE_HELD_CLASS);
        });
    });
    scheduleRequiredRender(() => {
        scheduleRequiredRender(() => {
            targetsByNode.forEach((targets) => targets.forEach((target) => releaseCollectionCardEntranceHold(target, hold)));
        });
    });
};

type CollectionRevealSelection = 'limited' | 'all-visible';

const selectVisibleCollectionItems = (scope: HTMLElement, root: HTMLElement | Window, nodes: readonly HTMLElement[], selection: CollectionRevealSelection = 'limited'): HTMLElement[] => {
    if (areCollectionCardRevealAnimationsDisabled(scope) || nodes.length === 0) return [];
    const viewport = root instanceof HTMLElement ? measureLayoutBox(root) : measureVisualViewportBox(scope);
    const visible: HTMLElement[] = [];
    for (const node of nodes) {
        const inView = resolveCollectionCardRevealTargets(node).some((target) => {
            const box = measureLayoutBox(target);
            return box.width > 0 && box.height > 0 && box.bottom > viewport.top && box.top < viewport.bottom && box.right > viewport.left && box.left < viewport.right;
        });
        if (inView) visible.push(node);
        if (selection === 'limited' && visible.length === COLLECTION_CARD_REVEAL_LIMIT) break;
    }
    return visible;
};

const revealVisibleCollectionItems = (scope: HTMLElement, root: HTMLElement, nodes: readonly HTMLElement[]): void => {
    armCollectionCardRevealTargetsForCommit(selectVisibleCollectionItems(scope, root, nodes));
};

export type { CollectionRevealSelection };
export { COLLECTION_CARD_REVEAL_CLASS_NAMES, COLLECTION_CARD_REVEAL_STYLE_PROPERTIES, revealVisibleCollectionItems, selectVisibleCollectionItems, COLLECTION_CARD_REVEAL_LIMIT, areCollectionCardRevealAnimationsDisabled, armCollectionCardRevealTargets, armCollectionCardRevealTargetsAtIndex, armCollectionCardRevealTargetsForCommit, clearCollectionCardRevealTarget, clearCollectionCardRevealHydrating, isCollectionCardRevealHydrating, markCollectionCardRevealHydrating, readCollectionCardRevealDelay, readStagedCollectionCardRevealDelay, releaseCollectionCardReveal, stageCollectionCardReveal, stageCollectionGridCardReveal };
