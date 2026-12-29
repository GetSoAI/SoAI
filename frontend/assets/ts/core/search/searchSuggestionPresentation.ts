/* SoAI - Shared search suggestion presentation [frontend/assets/ts/core/search/searchSuggestionPresentation.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { removeWithPresence } from '@core/animations/presence/public.ts';
import { captureReorderMotion } from '@core/animations/reorderMotion.ts';
import { dom } from '@core/dom/dom.ts';
import { clampNumber } from '@core/primitives/clampNumber.ts';
import { scrollElementIntoView } from '@core/scroll.ts';
import { SEARCH_RESULT_DATASET_ATTRIBUTES } from '@core/search/searchResultActivation.ts';
import { renderer, type RenderContext } from '@core/search/SearchResultsRenderer.ts';
import { renderSearchCategoryStateMarkup, type SearchCategoryStateMarkupOptions } from '@core/search/searchCategoryStateMarkup.ts';
import type { SearchItem } from '@core/search/searchTypes.ts';
import type { TrustedHtml } from '@core/security/public.ts';
import { EMPTY_UI_HTML, joinUiHtml, uiHtml } from '@core/security/uiHtml.ts';

const SEARCH_MOTION_TARGET_SELECTOR = '.search-category > .section-header, .search-item, .search-category-state, .search-no-results, .search-loading, .search-error, .reload-failure';

export const resolveSearchSuggestionControlKey = (element: HTMLElement): string => [element.dataset['action'] ?? '', element.dataset['searchCategory'] ?? '', ...SEARCH_RESULT_DATASET_ATTRIBUTES.map(({ attribute }) => element.getAttribute(attribute) ?? '')].join('\u0000');

const resolveSearchMotionKey = (element: HTMLElement): string | null => {
    if (element.classList.contains('search-item')) return resolveSearchSuggestionControlKey(element);
    if (element.classList.contains('section-header')) return element.parentElement?.getAttribute('data-search-category') ?? null;
    return null;
};

export const renderSearchSuggestionMessage = (type: 'searching' | 'preparing' | 'noResults' | 'error', message: string): TrustedHtml => {
    if (type === 'searching') return uiHtml`<div class="search-loading" role="status">${message}</div>`;
    if (type === 'error') return uiHtml`<div class="search-error" role="status"><div class="search-error-text">${message}</div></div>`;
    return uiHtml`<div class="search-no-results" role="status"><div class="search-no-results-text">${message}</div></div>`;
};

export const renderSearchSuggestionResultsMarkup = (items: SearchItem[], state: SearchCategoryStateMarkupOptions | undefined, context: RenderContext, extraState?: SearchCategoryStateMarkupOptions): TrustedHtml => uiHtml`${renderer.createMarkup(items, context)}${joinUiHtml([state, extraState].map((entry) => (entry ? renderSearchCategoryStateMarkup({ ...entry, categoryLink: context.categoryLink }) : EMPTY_UI_HTML)))}`;

export const replaceSearchSuggestionContent = (container: HTMLElement, markup: TrustedHtml, updateHtml: (container: HTMLElement, markup: TrustedHtml) => void): void => {
    const motion = container.classList.contains('u-hidden') ? null : captureReorderMotion(container, resolveSearchMotionKey, [], SEARCH_MOTION_TARGET_SELECTOR);
    updateHtml(container, markup);
    container.classList.remove('u-hidden');
    motion?.play();
};

export const removeSearchSuggestionCategoryState = (container: HTMLElement, category: string): boolean => {
    let removedFocus = false;
    for (const section of dom.resolveAll('.search-category[data-search-category-state]', container)) {
        if (!(section instanceof HTMLElement) || section.dataset['searchCategoryState'] !== category) continue;
        removedFocus ||= section.contains(section.ownerDocument.activeElement);
        section.setAttribute('data-presence-atomic', '');
        removeWithPresence(section);
    }
    return removedFocus;
};

export const moveSearchSuggestionSelection = (items: readonly HTMLElement[], index: number, delta: number): number => (items.length ? clampNumber(index + delta, -1, items.length - 1) : -1);

export const applySearchSuggestionSelection = (items: readonly HTMLElement[], selectedIndex: number, options: { scroll?: boolean } = {}): void => {
    items.forEach((item, index) => {
        item.classList.toggle('search-item-selected', index === selectedIndex);
        if (index === selectedIndex && options.scroll !== false) scrollElementIntoView(item, { block: 'nearest', behavior: 'smooth' });
    });
};
