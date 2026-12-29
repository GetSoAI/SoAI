/* SoAI - Shared routing header actions [frontend/assets/ts/core/routing/pages/basepagelayout/headerActions.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { dom, type DOMTarget } from '@core/dom/dom.ts';
import { queueHeaderActionsLayoutUpdate, shouldUpdateHeaderActionLayout } from '@core/routing/pages/basepagelayout/dom.ts';
import type { HeaderActionMenuCallbacks } from '@core/routing/pages/basepagelayout/effects.ts';
import type { BasePageLayoutState } from '@core/routing/pages/basepagelayout/state.ts';
import { isElementNode } from '@core/typeGuards.ts';
import { PAGE_TOOLBAR_MENU_SELECTOR } from '@core/routing/pages/pageActions.ts';

interface ResolveLayoutHeaderActionContextDependencies {
    resolveDomContextForHeaderActions?: (context?: Element | null) => Element | null;
    getDomContext: () => Element | null;
    container: HTMLElement | null;
}

interface HeaderActionMenuCallbacksDependencies {
    getActionsMenuBreakpoint?: () => number;
    getActionsMenuSidebarState?: () => boolean;
    onActionsMenuCollapsedChange?: (collapsed: boolean) => void;
}

const resolveLayoutHeaderActionContext = (context: Element | null | undefined, dependencies: ResolveLayoutHeaderActionContextDependencies): Element | null => {
    const overrideContext = dependencies.resolveDomContextForHeaderActions?.(context);
    if (overrideContext) {
        return overrideContext;
    }
    if (isElementNode(context)) {
        return context;
    }
    const resolvedContext = dependencies.getDomContext() || dependencies.container;
    return isElementNode(resolvedContext) ? resolvedContext : null;
};

const resolveLayoutHeaderActionsRoot = (resolveContext: (context?: Element | null) => Element | null): HTMLElement | null => {
    const context = resolveContext();
    if (!context) return null;
    const headerActions = dom.resolve(PAGE_TOOLBAR_MENU_SELECTOR, context);
    return headerActions instanceof HTMLElement ? headerActions : null;
};

const createLayoutHeaderActionMenuCallbacks = (dependencies: HeaderActionMenuCallbacksDependencies): HeaderActionMenuCallbacks => {
    const callbacks: HeaderActionMenuCallbacks = {};
    const getActionsMenuBreakpoint = dependencies.getActionsMenuBreakpoint;
    if (typeof getActionsMenuBreakpoint === 'function') {
        callbacks.getBreakpoint = getActionsMenuBreakpoint;
    }
    const getActionsMenuSidebarState = dependencies.getActionsMenuSidebarState;
    if (typeof getActionsMenuSidebarState === 'function') {
        callbacks.getSidebarState = getActionsMenuSidebarState;
    }
    const onActionsMenuCollapsedChange = dependencies.onActionsMenuCollapsedChange;
    if (typeof onActionsMenuCollapsedChange === 'function') {
        callbacks.onCollapsedChange = onActionsMenuCollapsedChange;
    }
    return callbacks;
};

const queueLayoutHeaderActionsLayoutUpdateForMutation = (state: BasePageLayoutState, target: DOMTarget, classes: string | string[], context: Element | null | undefined, resolveContext: (context?: Element | null) => Element | null, resolveRoot: () => HTMLElement | null): void => {
    if (shouldUpdateHeaderActionLayout(resolveContext, target, classes, context)) {
        queueHeaderActionsLayoutUpdate(state, resolveContext, resolveRoot);
    }
};

const queueLayoutHeaderActionsLayoutUpdate = (state: BasePageLayoutState, resolveContext: (context?: Element | null) => Element | null, resolveRoot: () => HTMLElement | null): void => {
    queueHeaderActionsLayoutUpdate(state, resolveContext, resolveRoot);
};

export { createLayoutHeaderActionMenuCallbacks, queueLayoutHeaderActionsLayoutUpdate, queueLayoutHeaderActionsLayoutUpdateForMutation, resolveLayoutHeaderActionContext, resolveLayoutHeaderActionsRoot };
export type { HeaderActionMenuCallbacksDependencies, ResolveLayoutHeaderActionContextDependencies };
