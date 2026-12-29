/* SoAI - Shared routing base page layout effects [frontend/assets/ts/core/routing/pages/basepagelayout/effects.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { PresentationOwner } from '@core/routing/router/types.ts';
import { dom } from '@core/dom/dom.ts';
import { createDynamicStyleScope } from '@core/dom/dynamicStyles.ts';
import { err } from '@core/routing/pages/basepagecore/actions.ts';
import { PageActionsMenuManager } from '@core/pageActionsMenu.ts';
import { PAGE_TOOLBAR_MENU_SELECTOR } from '@core/routing/pages/pageActions.ts';
import { resolveActiveSection } from '@core/pageTransitions.ts';
import { bindExternalLinks } from '@core/ui/modals/dialogs/externalLinkNavigation.ts';
import { isFiniteNumber, isFunction, isHTMLElement } from '@core/typeGuards.ts';
import type { BasePageLayoutState } from '@core/routing/pages/basepagelayout/state.ts';

interface HeaderActionMenuCallbacks {
    getBreakpoint?: () => number | null | undefined;
    getSidebarState?: () => boolean | null | undefined;
    onCollapsedChange?: (collapsed: boolean) => void;
}

interface HeaderActionMenuHost {
    container: Element | null;
    on: (target: EventTarget, event: string, listener: EventListener, options?: AddEventListenerOptions) => () => void;
    resolveHostContainer(): HTMLElement;
    showNotification: (message: string, type: 'info' | 'warning' | 'error' | 'success', duration?: number) => void;
    pageContext: {
        presentationOwner: PresentationOwner;
    };
}

const syncPrefixedSelectLabel = (select: HTMLSelectElement): void => {
    const parent = select.parentElement;
    if (!parent) return;
    const label = dom.resolve('.dropdown-select__selection-label', parent);
    const selectedOption = select.selectedOptions.item(0);
    const selectionLabel = selectedOption?.dataset['selectionLabel']?.trim() ?? '';
    if (!(label instanceof HTMLElement) || !selectionLabel) return;
    label.textContent = selectionLabel;
};

const bindPrefixedHeaderSelects = (host: HeaderActionMenuHost, state: BasePageLayoutState): void => {
    if (state.prefixedSelectObserver) return;
    const root = host.resolveHostContainer();
    const selects = dom.resolveAll('select[data-selection-prefix]', root).filter((select): select is HTMLSelectElement => select instanceof HTMLSelectElement);
    if (!selects.length) return;
    selects.forEach((select) => {
        syncPrefixedSelectLabel(select);
        host.on(select, 'change', () => syncPrefixedSelectLabel(select));
    });
    const observer = new MutationObserver(() => selects.forEach(syncPrefixedSelectLabel));
    selects.forEach((select) => observer.observe(select, { attributes: true, subtree: true, attributeFilter: ['selected'] }));
    state.prefixedSelectObserver = observer;
};

const bindHeaderActionMenu = (host: HeaderActionMenuHost, state: BasePageLayoutState, callbacks: HeaderActionMenuCallbacks = {}): void => {
    if (state.pageActionsMenu || !isHTMLElement(host.container)) return;
    const menu = dom.resolve(PAGE_TOOLBAR_MENU_SELECTOR, host.resolveHostContainer());
    if (!(menu instanceof HTMLElement)) return;
    if (state.pageActionsMenuStyleScope?.menu !== menu) {
        state.pageActionsMenuStyleScope?.release();
        state.pageActionsMenuStyleScope = { menu, release: createDynamicStyleScope(menu) };
    }

    const options: {
        host: HeaderActionMenuHost;
        breakpoint?: number;
        sidebarStateProvider?: () => boolean;
        onCollapsedChange?: (collapsed: boolean) => void;
    } = { host };

    const getBreakpoint = callbacks.getBreakpoint;
    if (isFunction(getBreakpoint)) {
        const breakpointValue = getBreakpoint();
        if (isFiniteNumber(breakpointValue) && breakpointValue > 0) {
            options.breakpoint = breakpointValue;
        }
    }

    const getSidebarState = callbacks.getSidebarState;
    if (isFunction(getSidebarState)) {
        options.sidebarStateProvider = (): boolean => getSidebarState() === true;
    }

    const onCollapsedChange = callbacks.onCollapsedChange;
    if (isFunction(onCollapsedChange)) {
        options.onCollapsedChange = onCollapsedChange;
    }

    const pageActionsMenu = new PageActionsMenuManager(options);
    if (!pageActionsMenu.initialize(host.resolveHostContainer())) {
        pageActionsMenu.dispose();
        return;
    }
    state.pageActionsMenu = pageActionsMenu;
};

const attachExternalLinkConfirmation = (host: HeaderActionMenuHost, state: BasePageLayoutState): void => {
    if (state.ctaLinkDisposer) return;
    const hostContainer = host.resolveHostContainer();
    if (!isHTMLElement(hostContainer)) {
        throw err('Host container required for external link confirmations');
    }
    const eventRoot = resolveActiveSection(hostContainer);
    if (!isHTMLElement(eventRoot)) {
        throw err('Mounted page section required for external link confirmations');
    }
    const controller = new AbortController();
    bindExternalLinks(eventRoot, host.pageContext.presentationOwner, controller.signal, host.showNotification);
    state.ctaLinkDisposer = () => controller.abort();
};

const updatePageActionsMenuState = (state: BasePageLayoutState): void => {
    state.pageActionsMenu?.updateDropdownState();
};

export { attachExternalLinkConfirmation, bindHeaderActionMenu, bindPrefixedHeaderSelects, updatePageActionsMenuState, type HeaderActionMenuCallbacks, type HeaderActionMenuHost };
