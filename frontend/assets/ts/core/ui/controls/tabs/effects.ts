/* SoAI - Shared UI tabs effects [frontend/assets/ts/core/ui/controls/tabs/effects.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { measureLayoutBox } from '@core/layout/elementGeometry.ts';
import { dom } from '@core/dom/dom.ts';
import { calculateTabScrollOffset } from '@core/ui/controls/tabs/service.ts';
import type { RightButtonConfig } from '@core/ui/controls/tabs/types.ts';
import { renderRightButtonsMarkup } from '@core/ui/controls/tabs/view.ts';

type ResolveElement = (selector: string) => Element | null;
type ResolveElements = (selector: string) => Element[];

interface RightButtonsRenderOptions {
    className: string;
    activeTab: string | null;
    rightButtons: Record<string, RightButtonConfig[]>;
    buttonsContainer: HTMLElement | null;
    resolveElement: ResolveElement;
}

const toHtmlElement = (value: Element | null): HTMLElement | null => (value instanceof HTMLElement ? value : null);

const resolveTabsNav = (resolveElement: ResolveElement, className: string): HTMLElement | null => toHtmlElement(resolveElement(`.${className}-nav`));

const updateTabButtonSelection = (tab: Element, isActive: boolean): void => {
    dom.toggleClass(tab, 'is-active', isActive);
    dom.setAttribute(tab, 'aria-selected', isActive ? 'true' : 'false');
};

const updateActiveTabState = (resolveElements: ResolveElements, className: string, activeTab: string | null): void => {
    resolveElements(`.${className}-tab`).forEach((tab) => {
        updateTabButtonSelection(tab, dom.getData(tab, 'tab') === activeTab);
    });
};

const updateTabSelectionState = (tab: HTMLElement, panel: HTMLElement, isActive: boolean): void => {
    updateTabButtonSelection(tab, isActive);
    dom.toggleClass(panel, 'is-active', isActive);
    dom.toggleClass(panel, 'u-hidden', !isActive);
    dom.setAttribute(panel, 'aria-hidden', isActive ? 'false' : 'true');
    panel.hidden = !isActive;
};

const updateTabAvailabilityState = (tab: HTMLElement, isAvailable: boolean): void => {
    dom.toggleClass(tab, 'u-hidden', !isAvailable);
    dom.setAttribute(tab, 'aria-hidden', isAvailable ? 'false' : 'true');
    tab.tabIndex = isAvailable ? 0 : -1;
    tab.hidden = !isAvailable;
};

const renderRightButtons = (options: RightButtonsRenderOptions): HTMLElement | null => {
    const resolvedContainer = options.buttonsContainer ?? toHtmlElement(options.resolveElement(`.${options.className}-buttons`));
    if (!resolvedContainer) {
        return null;
    }
    dom.setHTML(resolvedContainer, renderRightButtonsMarkup(options.activeTab, options.rightButtons), {
        escape: false
    });
    return resolvedContainer;
};

const scrollTabIntoView = (nav: HTMLElement | null, tabId: string, resolveElement: ResolveElement, behavior: ScrollBehavior): void => {
    if (!nav) {
        return;
    }
    const tabElement = resolveElement(`[data-tab="${tabId}"]`);
    if (!tabElement) {
        return;
    }
    const navBox = measureLayoutBox(nav);
    const transformScale = nav.offsetWidth > 0 && navBox.width > 0 ? navBox.width / nav.offsetWidth : 1;
    const scrollOffset = calculateTabScrollOffset(navBox, measureLayoutBox(tabElement)) / transformScale;
    if (scrollOffset !== 0) {
        nav.scrollBy({ left: scrollOffset, behavior });
    }
};

const scrollSelectedTabIntoView = (nav: HTMLElement): void => {
    const selected = dom.resolve('[data-tab][aria-selected="true"]', nav);
    const tabId = selected ? dom.getData(selected, 'tab') : null;
    if (tabId) scrollTabIntoView(nav, tabId, (selector) => dom.resolve(selector, nav), 'instant');
};

export { renderRightButtons, resolveTabsNav, scrollSelectedTabIntoView, scrollTabIntoView, updateActiveTabState, updateTabAvailabilityState, updateTabSelectionState };
