/* SoAI - Shared layout state UI [frontend/assets/ts/core/layout/sidebar/stateUi.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { dom } from '@core/dom/dom.ts';
import { measureLayoutViewport } from '@core/layout/elementGeometry.ts';
import { isCompactLayout } from '@core/layout/compact.ts';
import { getLayoutRuntimeManager } from '@core/runtime/LayoutManager.ts';
import { ARIA_HIDDEN_ATTR, SIDEBAR_COLLAPSED_CLASS, STYLE_DISPLAY } from '@core/layout/sidebar/dom.ts';
import type { SidebarState } from '@core/layout/sidebar/state.ts';
import type { SidebarVersionController } from '@core/layout/sidebar/version.ts';

const handleSidebarResize = (state: SidebarState): void => {
    const isMobile = isCompactLayout(measureLayoutViewport());
    if (state.mobile !== isMobile) state.mobileOpen = false;
    if (isMobile) state.peeking = false;
    state.mobile = isMobile;
};

const isSidebarCollapsed = (state: SidebarState): boolean => {
    return state.mobile ? !state.mobileOpen : state.desktopCollapsed && !state.peeking;
};

const canSidebarHoverPeek = (state: SidebarState): boolean => {
    return !state.mobile && state.desktopCollapsed && !state.peeking;
};

const projectSidebarBodyState = (collapsed: boolean): void => {
    const body = getLayoutRuntimeManager().getBody();
    body.classList.toggle('sidebar-collapsed', collapsed);
    body.classList.toggle('sidebar-expanded', !collapsed);
};

const updateSidebarStateUI = (state: SidebarState, domRefs: Map<string, HTMLElement | null>, versionController: SidebarVersionController, onMainStateIndicatorUpdate: () => void): void => {
    const collapsed = isSidebarCollapsed(state);
    const sidebar = domRefs.get('sidebar');
    const hamburger = domRefs.get('hamburger');
    if (sidebar) {
        const hidden = state.mobile && !state.mobileOpen;
        if (hidden && sidebar.contains(sidebar.ownerDocument.activeElement)) hamburger?.focus({ preventScroll: true });
        sidebar.inert = hidden;
        dom.toggleClass(sidebar, SIDEBAR_COLLAPSED_CLASS, collapsed);
        dom.toggleClass(sidebar, 'is-open', state.mobile && state.mobileOpen);
        dom.setAttribute(sidebar, ARIA_HIDDEN_ATTR, String(hidden));
    }

    const backdrop = domRefs.get('backdrop');
    if (backdrop) {
        const visible = !collapsed;
        dom.toggleClass(backdrop, 'is-visible', visible);
        dom.setAttribute(backdrop, ARIA_HIDDEN_ATTR, String(!visible));
    }

    projectSidebarBodyState(collapsed);

    if (hamburger) {
        dom.setStyle(hamburger, STYLE_DISPLAY, 'inline-flex');
        dom.toggleClass(hamburger, 'is-active', !collapsed);
        dom.setAttribute(hamburger, 'aria-expanded', String(!collapsed));
    }

    versionController.refreshVisibility();
    onMainStateIndicatorUpdate();
};

const resetSidebarBodyState = (): void => {
    projectSidebarBodyState(true);
};

const isSidebarExpanded = (state: SidebarState): boolean => {
    return !isSidebarCollapsed(state);
};

const compactSidebarState = (state: SidebarState): boolean => {
    const wasExpanded = isSidebarExpanded(state);
    if (state.mobile) {
        state.mobileOpen = false;
    } else {
        state.desktopCollapsed = true;
        state.peeking = false;
    }
    return wasExpanded;
};

const toggleSidebarState = (state: SidebarState, hoverPeekOpening: boolean = false): void => {
    if (state.mobile) {
        state.mobileOpen = !state.mobileOpen;
        return;
    }
    state.desktopCollapsed = isSidebarExpanded(state) && !(state.peeking && hoverPeekOpening);
    state.peeking = false;
};

const setSidebarHoverPeekState = (state: SidebarState, peeking: boolean): boolean => {
    if (peeking && !canSidebarHoverPeek(state)) {
        return false;
    }
    if (state.peeking === peeking) {
        return false;
    }
    state.peeking = peeking;
    return true;
};

export { canSidebarHoverPeek, compactSidebarState, handleSidebarResize, isSidebarCollapsed, isSidebarExpanded, resetSidebarBodyState, setSidebarHoverPeekState, toggleSidebarState, updateSidebarStateUI };
