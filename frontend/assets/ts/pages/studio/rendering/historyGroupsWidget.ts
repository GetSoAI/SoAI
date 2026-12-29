/* SoAI - Keyed Studio history date sections [frontend/assets/ts/pages/studio/rendering/historyGroupsWidget.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { readCollectionAnchorOffset, restoreCollectionAnchorOffset } from '@core/data/boundedcollectionrenderer/scrollRoot.ts';
import { captureReorderMotion } from '@core/animations/reorderMotion.ts';
import { i18n } from '@core/i18n/index.ts';
import { measureViewportBox } from '@core/layout/elementGeometry.ts';
import { dom } from '@core/dom/dom.ts';
import { patchOrderedChildren } from '@core/dom/orderedChildPatching.ts';
import { requireSingleRootElement } from '@core/dom/parseSingleRootElement.ts';
import { requireStudioChild } from '@pages/studio/dom.ts';
import { updateStudioDisclosureText } from '@pages/studio/rendering/composerElementsWidget.ts';
import { renderHistoryGroup } from '@pages/studio/rendering/historyWidget.ts';

interface HistoryDateSection {
    readonly label: string;
    readonly rows: readonly HTMLElement[];
}

const HISTORY_GROUP_COUNT_LIMIT = 9_999;
const HISTORY_ITEM_SELECTOR = ':scope > .studio-history-date-section > .studio-history-group-items > [data-history]';

const HISTORY_SECTION_CLASS = '.studio-history-date-section';
const HISTORY_SECTION_SELECTOR = `:scope > ${HISTORY_SECTION_CLASS}`;
const HISTORY_MOTION_SELECTOR = `${HISTORY_ITEM_SELECTOR}, ${HISTORY_SECTION_SELECTOR} > .studio-history-group > *, :scope > .studio-history-footer`;

const historyMotionKey = (element: HTMLElement): string | null => {
    const group = element.closest<HTMLElement>(HISTORY_SECTION_CLASS)?.dataset['group'];
    return element.dataset['history'] ?? (group === undefined ? null : `${group} ${element.className}`);
};

const captureHistoryMotion = (list: HTMLElement) => captureReorderMotion(list, historyMotionKey, [], HISTORY_MOTION_SELECTOR);

const historyElements = (root: Element, selector: string): HTMLElement[] => dom.resolveAll(selector, root).filter((node): node is HTMLElement => node instanceof HTMLElement);

const departingHistoryElements = (list: HTMLElement, wanted: ReadonlySet<string>): HTMLElement[] => {
    const sections = historyElements(list, HISTORY_SECTION_SELECTOR).flatMap((section) => {
        const rows = historyElements(section, '[data-history]');
        const departing = rows.filter((row) => !wanted.has(row.dataset['history'] ?? ''));
        return departing.length === rows.length ? [section] : departing;
    });
    const placeholders = historyElements(list, wanted.size > 0 ? ':scope > :is(.studio-history-loading, .studio-history-empty)' : ':scope > .studio-history-loading');
    return [...sections, ...placeholders];
};

const syncHistoryGroups = (list: HTMLElement, wanted: ReadonlyMap<string, HistoryDateSection>, footer: HTMLElement): void => {
    const existing = new Map(historyElements(list, HISTORY_SECTION_SELECTOR).map((section) => [section.dataset['group'], section]));
    let anchor = existing.values().next().value ?? footer;
    for (const [key, { label, rows }] of wanted) {
        const section = existing.get(key) ?? requireSingleRootElement({ documentRef: list.ownerDocument, html: renderHistoryGroup(key, label) });
        if (section !== anchor) list.insertBefore(section, anchor);
        const next = section.nextElementSibling;
        anchor = next instanceof HTMLElement && next.classList.contains('studio-history-date-section') ? next : footer;
        const heading = requireStudioChild(section, '.studio-history-group-label', HTMLElement);
        updateStudioDisclosureText(heading, label);
        const count = requireStudioChild(section, '[data-studio-ref="history-group-count"]', HTMLElement);
        const displayed = Math.min(rows.length, HISTORY_GROUP_COUNT_LIMIT);
        const overflow = rows.length > HISTORY_GROUP_COUNT_LIMIT;
        const value = i18n.formatNumber(displayed, { useGrouping: !overflow });
        const countParameters = { count: overflow ? `${value}+` : value };
        const countText = displayed === 1 ? i18n.t('studio.history.elements.singular', countParameters) : i18n.t('studio.history.elements.plural', countParameters);
        updateStudioDisclosureText(count, countText, count.textContent !== '');
        const group = requireStudioChild(section, '.studio-history-group-items', HTMLElement);
        patchOrderedChildren({
            existingParent: group,
            desiredChildren: rows,
            resolveChildKey: (row) => row.dataset['history'] ?? null,
            insertChild: (parent, row, before) => parent.insertBefore(row, before),
            patchChild: () => false,
            removeChild: (row) => row.remove(),
            replaceUnsupportedChildren: () => {
                throw new Error('Studio history group requires unique task rows');
            }
        });
    }
    for (const [key, section] of existing) if (key === undefined || !wanted.has(key)) section.remove();
};

const firstHistoryItemAfter = (rows: HTMLCollection, top: number): number => {
    let start = 0;
    let end = rows.length;
    while (start < end) {
        const middle = Math.floor((start + end) / 2);
        const row = rows.item(middle);
        if (row !== null && measureViewportBox(row).bottom <= top) start = middle + 1;
        else end = middle;
    }
    return start;
};

const visibleHistoryItems = (list: HTMLElement, root: HTMLElement, limit: number): HTMLElement[] => {
    const viewport = measureViewportBox(root);
    const visible: HTMLElement[] = [];
    for (const group of historyElements(list, ':scope > .studio-history-date-section > .studio-history-group-items')) {
        const bounds = measureViewportBox(group);
        if (bounds.top >= viewport.bottom) break;
        if (bounds.bottom <= viewport.top) continue;
        const rows = group.children;
        for (let index = firstHistoryItemAfter(rows, viewport.top); index < rows.length; index += 1) {
            const row = rows.item(index);
            if (!(row instanceof HTMLElement) || measureViewportBox(row).top >= viewport.bottom) break;
            visible.push(row);
            if (visible.length === limit) return visible;
        }
    }
    return visible;
};

interface HistoryScrollAnchor {
    readonly id: string;
    readonly offset: number;
}

const captureHistoryAnchor = (list: HTMLElement, root: HTMLElement): HistoryScrollAnchor | null => {
    const row = visibleHistoryItems(list, root, 1)[0];
    const id = row?.dataset['history'];
    return row === undefined || id === undefined ? null : { id, offset: readCollectionAnchorOffset(root, row) };
};

const restoreHistoryAnchor = (root: HTMLElement, row: HTMLElement | undefined, anchor: HistoryScrollAnchor): void => {
    if (row !== undefined) restoreCollectionAnchorOffset(root, row, anchor.offset);
};

export { captureHistoryAnchor, captureHistoryMotion, departingHistoryElements, HISTORY_ITEM_SELECTOR, historyElements, restoreHistoryAnchor, syncHistoryGroups, visibleHistoryItems };
export type { HistoryScrollAnchor };
