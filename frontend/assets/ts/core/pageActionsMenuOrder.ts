/* SoAI - Semantic ordering for overflow menu controls [frontend/assets/ts/core/pageActionsMenuOrder.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { dom } from '@core/dom/dom.ts';

const MENU_ORDER_ATTRIBUTE = 'data-page-actions-menu-order';

export const reorderPageActionsMenuChildren = (menu: HTMLElement, children: readonly Element[]): void => {
    const active = menu.ownerDocument.activeElement;
    const retained = children.filter((element) => element.parentElement === menu);
    for (const [index, element] of retained.entries()) {
        const current = menu.children.item(index);
        if (current !== element) menu.insertBefore(element, current);
    }
    if (active instanceof HTMLElement && menu.contains(active) && active !== menu.ownerDocument.activeElement) active.focus({ preventScroll: true });
};

export const orderPageActionsMenu = (menu: HTMLElement): void => {
    const entries = Array.from(menu.children, (element, index) => {
        const value = element.getAttribute(MENU_ORDER_ATTRIBUTE) ?? dom.resolve(`[${MENU_ORDER_ATTRIBUTE}]`, element)?.getAttribute(MENU_ORDER_ATTRIBUTE);
        const order = value === null || value === undefined ? index : Number(value);
        if (!Number.isFinite(order)) throw new Error('Page action menu order must be finite');
        return { element, order, index, search: element.matches('.page-header-search') };
    });
    entries.sort((left, right) => Number(right.search) - Number(left.search) || left.order - right.order || left.index - right.index);
    reorderPageActionsMenuChildren(
        menu,
        entries.map((entry) => entry.element)
    );
};
