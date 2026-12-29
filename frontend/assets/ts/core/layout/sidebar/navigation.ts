/* SoAI - Shared layout navigation [frontend/assets/ts/core/layout/sidebar/navigation.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { dom } from '@core/dom/dom.ts';
import { syncAttributeValue } from '@core/dom/patching.ts';
import { getRouteRegistry, getSidebarComponentTargets } from '@core/routeregistry/service.ts';
import type { SidebarComponentTargets } from '@core/routeregistry/contracts.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';
import type { NavigationEventDetail } from '@core/navigationEvents.ts';
import type { Router } from '@core/routing/router/Router.ts';
import type { RoutePane } from '@core/routing/router/RoutePane.ts';
import { isString } from '@core/typeGuards.ts';
import { findSidebarPageLink, resolveHTMLElement, SIDEBAR_ACTIVE_LINK_SELECTOR, SIDEBAR_LINK_SELECTOR } from '@core/layout/sidebar/dom.ts';
import type { SidebarNavigationIntent } from '@core/layout/sidebar/contracts.ts';
import { findPagePaneCloseNeighbor } from '@core/pagepanes/closing.ts';
import { isPagePaneVisuallyClosing } from '@core/pagepanes/motionStage.ts';
import { clearSidebarActiveRail, updateSidebarActiveRail } from '@core/layout/sidebar/activeRail.ts';

interface SidebarNavigationSelection {
    readonly pageId: string;
    readonly departingPanes: ReadonlyMap<RoutePane, string>;
}

const sidebarNavigationSelections = new WeakMap<HTMLElement, SidebarNavigationSelection>();

const clearSidebarNavigation = (menu: HTMLElement): void => {
    sidebarNavigationSelections.delete(menu);
    clearSidebarActiveRail(menu);
};

const setSidebarActiveLink = (menu: HTMLElement | null, link: HTMLElement | null): void => {
    if (!menu) return;
    const pageId = link?.getAttribute('data-page');
    if (pageId && getRouteRegistry()[pageId]?.sidebar?.activateOnNavigation === false) return;
    const previousLink = resolveHTMLElement(SIDEBAR_ACTIVE_LINK_SELECTOR, menu);
    if (previousLink && previousLink !== link) syncAttributeValue(previousLink, 'data-active', null);
    if (link) syncAttributeValue(link, 'data-active', 'true');
    updateSidebarActiveRail(menu, link);
};

const setSidebarActiveByPage = (menu: HTMLElement | null, pageId: string): void => {
    setSidebarActiveLink(menu, findSidebarPageLink(menu, pageId));
};

const syncSidebarVisiblePanes = (router: Router | null, menu: HTMLElement | null, routeComponentMap: SidebarComponentTargets): void => {
    if (!router || !menu) return;
    const selection = sidebarNavigationSelections.get(menu);
    const selecting = selection !== undefined && resolveHTMLElement(SIDEBAR_ACTIVE_LINK_SELECTOR, menu)?.dataset['page'] === selection.pageId;
    const visiblePages = new Set<string>();
    for (const pane of router.pagePanes.getPanes()) {
        if (!pane.presentation.isVisible() || !pane.currentRoute || isPagePaneVisuallyClosing(router.pagePanes.getPaneSlot(pane).root)) continue;
        if (selecting && selection.departingPanes.get(pane) === pane.currentRoute) continue;
        const component = router.parseRoute(pane.currentRoute)?.route?.component;
        if (component) visiblePages.add(routeComponentMap[component] || component);
    }
    const registry = getRouteRegistry();
    for (const link of dom.resolveAll(SIDEBAR_LINK_SELECTOR, menu)) {
        if (!(link instanceof HTMLElement)) continue;
        const pageId = link.dataset['page'];
        const visible = pageId !== undefined && visiblePages.has(pageId) && registry[pageId]?.sidebar?.activateOnNavigation !== false;
        syncAttributeValue(link, 'data-pane-visible', visible ? 'true' : null);
    }
};

type RequestedHashComponent = { type: 'component'; component: string | null } | { type: 'unknown'; error: Error };

const readRequestedHashComponent = (router: Router): RequestedHashComponent => {
    const requested = router.getRouteFromHash();
    if (!requested) return { type: 'component', component: null };
    try {
        return { type: 'component', component: router.parseRoute(requested)?.route?.component || requested };
    } catch (error) {
        return { type: 'unknown', error: ensureError(error) };
    }
};

const resolveRequestedHashComponent = (router: Router): string | null => {
    const requested = readRequestedHashComponent(router);
    return requested.type === 'component' ? requested.component : null;
};

const syncSidebarWithCurrentRoute = (router: Router | null, menu: HTMLElement | null, routeComponentMap: SidebarComponentTargets): void => {
    if (!router) return;
    syncSidebarVisiblePanes(router, menu, routeComponentMap);
    const selection = menu ? sidebarNavigationSelections.get(menu) : null;
    if (selection && menu && resolveHTMLElement(SIDEBAR_ACTIVE_LINK_SELECTOR, menu)?.dataset['page'] === selection.pageId) return;
    const focused = router.pagePanes.getFocusedPane();
    const successor = focused && isPagePaneVisuallyClosing(router.pagePanes.getPaneSlot(focused).root) ? findPagePaneCloseNeighbor(router.pagePanes, focused) : null;
    const established = successor?.currentRoute || router.getCurrentRoute();
    const component = established ? router.parseRoute(established)?.route?.component || established : resolveRequestedHashComponent(router);
    if (component) {
        setSidebarActiveByPage(menu, routeComponentMap[component] || component);
    }
};

const navigateSidebarTo = (router: Router | null, pageId: string, menu: HTMLElement | null, intent: SidebarNavigationIntent = 'select'): void => {
    const navigationIntent = pageId === 'search' && intent === 'select' ? 'navigate' : intent;
    setSidebarActiveByPage(menu, pageId);
    if (!router) {
        errorHandler.error('Sidebar', 'Router not available for navigation', { hasRouter: false });
        return;
    }
    const routeComponentMap = getSidebarComponentTargets();
    const departingPanes = new Map<RoutePane, string>();
    const selection: SidebarNavigationSelection = { pageId, departingPanes };
    if (menu && getRouteRegistry()[pageId]?.sidebar?.activateOnNavigation !== false) {
        const origin = router.pagePanes.getFocusedPane();
        const route = router.parseRoute(pageId)?.route;
        const placement = origin && route ? router.pagePanes.navigation.decidePlacement(origin, route, navigationIntent) : null;
        for (const pane of router.pagePanes.getPanes()) {
            const departing = placement?.type === 'target' ? placement.paneId === pane.id : placement?.type === 'restore' ? placement.displaced?.paneId === pane.id : placement?.type === 'exclusive' && placement.affectedPaneIds.includes(pane.id);
            if (departing && pane.currentRoute && router.parseRoute(pane.currentRoute)?.route.component !== route?.component) departingPanes.set(pane, pane.currentRoute);
        }
        sidebarNavigationSelections.set(menu, selection);
        syncSidebarVisiblePanes(router, menu, routeComponentMap);
    }
    router
        .navigate({ path: pageId, meta: { source: 'sidebar' } }, { intent: navigationIntent })
        .finally(() => {
            if (menu && sidebarNavigationSelections.get(menu) !== selection) return;
            if (menu) sidebarNavigationSelections.delete(menu);
            const selected = menu ? resolveHTMLElement(SIDEBAR_ACTIVE_LINK_SELECTOR, menu) : null;
            if (selected?.getAttribute('data-page') === pageId) syncSidebarWithCurrentRoute(router, menu, routeComponentMap);
            else syncSidebarVisiblePanes(router, menu, routeComponentMap);
        })
        .catch((error) => errorHandler.warn('Sidebar', 'Sidebar navigation failed', error));
};

const resolveRouteFromNavigationDetail = (detail: NavigationEventDetail | null = null): string | null => {
    const routeValue = detail?.['route'];
    return isString(routeValue) ? routeValue : null;
};

const resolveComponentFromNavigationDetail = (detail: NavigationEventDetail | null = null): string | null => {
    const componentValue = detail?.['component'];
    return isString(componentValue) ? componentValue : null;
};

export { clearSidebarNavigation, navigateSidebarTo, resolveComponentFromNavigationDetail, resolveRouteFromNavigationDetail, setSidebarActiveByPage, setSidebarActiveLink, syncSidebarVisiblePanes, syncSidebarWithCurrentRoute };
