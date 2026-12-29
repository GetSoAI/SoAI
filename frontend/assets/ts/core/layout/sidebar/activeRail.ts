/* SoAI - Motion of the sidebar's focused-page rail [frontend/assets/ts/core/layout/sidebar/activeRail.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isPresenceAnimating, isPresenceExiting } from '@core/animations/presence/public.ts';
import { glideReorderTarget } from '@core/animations/reorderMotion.ts';
import { dom } from '@core/dom/dom.ts';
import { syncAttributeValue, syncStyleProperty } from '@core/dom/patching.ts';
import { measureLayoutBox } from '@core/layout/elementGeometry.ts';
import { resolveHTMLElement, SIDEBAR_ACTIVE_LINK_SELECTOR } from '@core/layout/sidebar/dom.ts';

interface SidebarActiveRail {
    readonly element: HTMLElement;
    top: number;
    page: string | null;
    frame: number | null;
}

const AT_ANCHOR = { x: 0, y: 0 };
const sidebarRails = new WeakMap<HTMLElement, SidebarActiveRail>();

const updateSidebarActiveRail = (menu: HTMLElement, link: HTMLElement | null): void => {
    let rail = sidebarRails.get(menu);
    const row = link?.parentElement;
    const page = link?.dataset['page'];
    if (!link || !page || !row || isPresenceExiting(row) || link.offsetParent === null) {
        if (rail) {
            rail.page = null;
            syncAttributeValue(rail.element, 'data-visible', null);
        }
        return;
    }
    if (!rail) {
        const element = dom.create('span', { className: 'sidebar-active-rail', 'aria-hidden': 'true' });
        dom.appendChild(menu, element);
        rail = { element, top: 0, page: null, frame: null };
        sidebarRails.set(menu, rail);
    }
    const box = measureLayoutBox(link);
    const top = box.top - measureLayoutBox(menu).top + menu.scrollTop - menu.clientTop;
    const previousTop = rail.top;
    const previousPage = rail.page;
    rail.top = top;
    rail.page = page;
    syncStyleProperty(rail.element, '--sidebar-active-rail-top', `${top}px`);
    syncStyleProperty(rail.element, '--sidebar-active-rail-height', `${box.height}px`);
    if (previousPage === null) glideReorderTarget(rail.element, AT_ANCHOR, undefined, false);
    else if (previousPage !== page) glideReorderTarget(rail.element, AT_ANCHOR, { x: 0, y: previousTop - top });
    syncAttributeValue(rail.element, 'data-visible', 'true');
};

const followSidebarActiveRail = (menu: HTMLElement): void => {
    updateSidebarActiveRail(menu, resolveHTMLElement(SIDEBAR_ACTIVE_LINK_SELECTOR, menu));
    const rail = sidebarRails.get(menu);
    const view = menu.ownerDocument.defaultView;
    if (!rail || !view || rail.frame !== null || rail.page === null) return;
    const step = (): void => {
        rail.frame = null;
        if (!menu.isConnected || rail.page === null) return;
        updateSidebarActiveRail(menu, resolveHTMLElement(SIDEBAR_ACTIVE_LINK_SELECTOR, menu));
        if (Array.from(menu.children).some((row) => row instanceof HTMLLIElement && (isPresenceAnimating(row) || row.getAnimations().some((animation) => animation.pending || animation.playState === 'running')))) {
            rail.frame = view.requestAnimationFrame(step);
        }
    };
    rail.frame = view.requestAnimationFrame(step);
};

const clearSidebarActiveRail = (menu: HTMLElement): void => {
    const rail = sidebarRails.get(menu);
    if (!rail) return;
    if (rail.frame !== null) menu.ownerDocument.defaultView?.cancelAnimationFrame(rail.frame);
    glideReorderTarget(rail.element, AT_ANCHOR, undefined, false);
    sidebarRails.delete(menu);
};

export { clearSidebarActiveRail, followSidebarActiveRail, updateSidebarActiveRail };
