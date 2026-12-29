/* SoAI - Shared layout space [frontend/assets/ts/core/layout/header/actionzonemanager/space.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { measureLayoutBox } from '@core/layout/elementGeometry.ts';
import { INTERFACE_SCALE_CHANGED_EVENT } from '@core/layout/interfaceScale.ts';
import { getWindow } from '@core/environment/public.ts';
import { HEADER_ACTION_IDS } from '@core/headeractions/constants.ts';
import type { ActionEntry, ActionZoneManagerHost, ActionZoneManagerState } from '@core/layout/header/actionzonemanager/types.ts';

const SPACE_SUPPRESSED_CLASS = 'header-action-button--space-suppressed';

const readPixelValue = (value: string): number => {
    const parsed = Number.parseFloat(value);
    return Number.isFinite(parsed) ? parsed : 0;
};

const resolveHTMLElement = (element: Element | null): HTMLElement | null => (element instanceof HTMLElement ? element : null);

const getLayoutChildren = (element: HTMLElement): HTMLElement[] =>
    Array.from(element.children).filter((child): child is HTMLElement => {
        if (!(child instanceof HTMLElement) || !child.getClientRects().length) return false;
        const position = getWindow().getComputedStyle(child).position;
        return position !== 'absolute' && position !== 'fixed';
    });

const readStylePixelValue = (style: CSSStyleDeclaration, property: string): number => readPixelValue(style.getPropertyValue(property));

const readColumnGap = (element: HTMLElement): number => {
    const style = getWindow().getComputedStyle(element);
    const columnGap = readStylePixelValue(style, 'column-gap');
    return columnGap > 0 ? columnGap : readStylePixelValue(style, 'gap');
};

const readElementWidth = (element: HTMLElement): number => {
    const rectWidth = measureLayoutBox(element).width;
    if (rectWidth > 0) {
        return rectWidth;
    }
    return readStylePixelValue(getWindow().getComputedStyle(element), 'width');
};

const readHorizontalMargin = (element: HTMLElement): number => {
    const style = getWindow().getComputedStyle(element);
    return readStylePixelValue(style, 'margin-left') + readStylePixelValue(style, 'margin-right');
};

const readRequiredWidth = (element: HTMLElement, replacement: { element: HTMLElement; width: number }): number => {
    const children = getLayoutChildren(element).filter((child) => child !== replacement.element || replacement.width > 0);
    if (!children.length) return 0;
    const childWidth = children.reduce((total, child) => {
        const width = child === replacement.element ? replacement.width : readElementWidth(child);
        return total + width + readHorizontalMargin(child);
    }, 0);
    return childWidth + readColumnGap(element) * (children.length - 1);
};

const readHorizontalPadding = (element: HTMLElement): number => {
    const style = getWindow().getComputedStyle(element);
    return readStylePixelValue(style, 'padding-left') + readStylePixelValue(style, 'padding-right');
};

const resolveActionEntry = (state: ActionZoneManagerState, actionId: string): ActionEntry | null => {
    const entry = state.actions.get(actionId);
    if (!entry || !state.container || entry.element.parentElement !== state.container) {
        return null;
    }
    return entry;
};

const calculateAllowedOptionalCount = (headerElement: HTMLElement, actionZone: HTMLElement, optionalEntries: ActionEntry[]): number => {
    const actionHost = resolveHTMLElement(actionZone.parentElement);
    if (!actionHost) {
        return 0;
    }
    const requiredButtons = getLayoutChildren(actionZone).filter((button) => !optionalEntries.some((entry) => entry.element === button));
    const actionGap = readColumnGap(actionZone);
    const hostGap = readColumnGap(actionHost);
    const requiredZoneWidth = requiredButtons.reduce((total, button) => total + readElementWidth(button), 0) + Math.max(0, requiredButtons.length - 1) * actionGap;
    const actionHostRequiredWidth = readHorizontalPadding(actionHost) + readRequiredWidth(actionHost, { element: actionZone, width: requiredZoneWidth });
    const headerRequiredWidth = readRequiredWidth(headerElement, { element: actionHost, width: actionHostRequiredWidth });
    let remainingWidth = headerElement.clientWidth - readHorizontalPadding(headerElement) - headerRequiredWidth;
    let allowedCount = 0;
    for (const entry of optionalEntries) {
        const requiredWidth = readElementWidth(entry.element) + (requiredButtons.length + allowedCount > 0 ? actionGap : hostGap);
        if (remainingWidth < requiredWidth) {
            return allowedCount;
        }
        remainingWidth -= requiredWidth;
        allowedCount += 1;
    }
    return allowedCount;
};

interface ActionSpace {
    readonly entries: readonly ActionEntry[];
    readonly allowedCount: number;
}

const measureActionSpace = (state: ActionZoneManagerState, host: ActionZoneManagerHost): ActionSpace | null => {
    const headerElement = host.getDom('header');
    if (!headerElement || !headerElement.isConnected) {
        return null;
    }
    const actionZone = resolveHTMLElement(state.container);
    if (!actionZone) {
        return null;
    }

    const scrollEntry = resolveActionEntry(state, HEADER_ACTION_IDS.scrollToTop);
    const restartEntry = resolveActionEntry(state, HEADER_ACTION_IDS.restartReminder);
    const diskEntry = resolveActionEntry(state, HEADER_ACTION_IDS.lowDiskSpace);
    const entries = [scrollEntry, restartEntry, diskEntry].filter((entry): entry is ActionEntry => entry !== null);
    if (entries.length === 0) return null;
    return { entries, allowedCount: calculateAllowedOptionalCount(headerElement, actionZone, entries) };
};

const applyActionSpace = (space: ActionSpace | null): void => {
    space?.entries.forEach((entry, index) => {
        entry.element.classList.toggle(SPACE_SUPPRESSED_CLASS, index >= space.allowedCount);
    });
};

const cancelActionZoneSpaceUpdate = (state: ActionZoneManagerState): void => {
    if (state.layoutFrameId === null) return;
    getWindow().cancelAnimationFrame(state.layoutFrameId);
    state.layoutFrameId = null;
};

const updateActionSpace = (state: ActionZoneManagerState, host: ActionZoneManagerHost): void => {
    cancelActionZoneSpaceUpdate(state);
    applyActionSpace(measureActionSpace(state, host));
};

const queueActionZoneSpaceUpdate = (state: ActionZoneManagerState, host: ActionZoneManagerHost, measured: ActionSpace | null = null): void => {
    cancelActionZoneSpaceUpdate(state);
    state.layoutFrameId = getWindow().requestAnimationFrame(() => {
        state.layoutFrameId = null;
        applyActionSpace(measured ?? measureActionSpace(state, host));
    });
};

const bindActionZoneSpaceUpdates = (state: ActionZoneManagerState, host: ActionZoneManagerHost): void => {
    const windowRef = getWindow();
    const headerElement = resolveHTMLElement(host.getDom('header'));
    const actionZone = resolveHTMLElement(state.container);
    const resizeHandler = (): void => queueActionZoneSpaceUpdate(state, host);
    const cleanupWindow = host.on(windowRef, 'resize', resizeHandler);
    const cleanupScale = host.on(windowRef, INTERFACE_SCALE_CHANGED_EVENT, resizeHandler);
    const observer =
        typeof ResizeObserver === 'function'
            ? new ResizeObserver(() => {
                  const measured = measureActionSpace(state, host);
                  if (measured !== null) queueActionZoneSpaceUpdate(state, host, measured);
              })
            : null;
    if (observer) {
        if (headerElement) {
            observer.observe(headerElement);
            for (const child of headerElement.children) observer.observe(child);
        }
        if (actionZone) {
            observer.observe(actionZone);
        }
    }
    state.layoutCleanup = () => {
        if (typeof cleanupWindow === 'function') {
            cleanupWindow();
        }
        if (typeof cleanupScale === 'function') {
            cleanupScale();
        }
        observer?.disconnect();
        cancelActionZoneSpaceUpdate(state);
    };
};

export { bindActionZoneSpaceUpdates, queueActionZoneSpaceUpdate, updateActionSpace };
