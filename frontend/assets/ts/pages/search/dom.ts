/* SoAI - Search page DOM contracts [frontend/assets/ts/pages/search/dom.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { dom } from '@core/dom/dom.ts';
import type { PageDomHost } from '@core/routing/pages/pageDomHost.ts';
import type { SearchUiRefs, SearchLandingUiRefs } from '@pages/search/types.ts';

export const requireSearchResultsContainer = (host: PageDomHost): HTMLElement => host.pageDom.requireHTMLElement('#search-results');
export const requireNoResultsContainer = (host: PageDomHost): HTMLElement => host.pageDom.requireHTMLElement('#no-results');
export const requireNoResultsIcon = (host: PageDomHost): HTMLElement => host.pageDom.requireHTMLElement('#no-results-icon');
export const requireTabsContainer = (host: PageDomHost): HTMLElement => host.pageDom.requireHTMLElement('#search-tabs-container');
export const requireNoResultsTitle = (host: PageDomHost): HTMLElement => host.pageDom.requireHTMLElement('#no-results-title');
export const requireNoResultsMessage = (host: PageDomHost): HTMLElement => host.pageDom.requireHTMLElement('#no-results-message');

export const requireSearchUi = (host: PageDomHost): SearchUiRefs => {
    return {
        resultsContainer: requireSearchResultsContainer(host),
        noResultsContainer: requireNoResultsContainer(host),
        noResultsIcon: requireNoResultsIcon(host),
        tabsContainer: requireTabsContainer(host),
        noResultsTitle: requireNoResultsTitle(host),
        noResultsMessage: requireNoResultsMessage(host)
    };
};

export const requireSearchLandingUi = (host: PageDomHost): SearchLandingUiRefs => ({
    content: host.pageDom.requireHTMLElement('.search-content'),
    root: host.pageDom.requireHTMLElement('.search-container--landing'),
    logo: host.pageDom.requireHTMLElement('#search-landing-logo'),
    combobox: host.pageDom.requireHTMLElement('#search-landing-combobox'),
    field: host.pageDom.requireHTMLElement('#search-landing-field'),
    panel: host.pageDom.requireHTMLElement('#search-landing-suggestions'),
    recent: host.pageDom.requireHTMLElement('#search-landing-recent'),
    status: host.pageDom.requireHTMLElement('#search-landing-status')
});
export const collectLandingItems = (panel: HTMLElement): HTMLElement[] => dom.resolveAll('.search-item', panel).filter((element): element is HTMLElement => element instanceof HTMLElement);
export const requireLandingRecovery = (panel: HTMLElement): HTMLElement => {
    const element = dom.resolve('.reload-failure', panel);
    if (!(element instanceof HTMLElement)) throw new Error('Search permission failure requires recovery controls');
    return element;
};

export const collectLandingControls = (panel: HTMLElement): HTMLElement[] => dom.resolveAll('button', panel).filter((element): element is HTMLElement => element instanceof HTMLElement);

export const canFocusSearchLanding = (root: HTMLElement, input: HTMLInputElement): boolean => {
    const pane = root.closest('[data-pane-focused]');
    if (pane && pane.getAttribute('data-pane-focused') !== 'true') return false;
    const active = root.ownerDocument.activeElement;
    return active === root.ownerDocument.body || active === input || (active instanceof HTMLElement && (root.contains(active) || active.contains(root) || active.closest('.sidebar') !== null));
};

export const requireSearchLandingFieldControl = (host: PageDomHost): HTMLElement => host.pageDom.requireHTMLElement('#search-landing-field .searchbar-container');
