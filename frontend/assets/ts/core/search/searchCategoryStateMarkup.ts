/* SoAI - Search category state markup [frontend/assets/ts/core/search/searchCategoryStateMarkup.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import { renderSearchCategoryHeading, type SearchCategoryLink } from '@core/search/searchCategoryHeading.ts';
import { resolveSearchCategoryLabel } from '@core/search/searchCategory.ts';
import type { TrustedHtml } from '@core/security/public.ts';
import { uiAttr, uiHtml } from '@core/security/uiHtml.ts';

type SearchCategoryStateType = 'loading' | 'empty' | 'error';

interface SearchCategoryStateMarkupOptions {
    categoryLink?: SearchCategoryLink | undefined;
    category: string;
    type: SearchCategoryStateType;
    message: string;
}

const renderSearchCategoryStateMarkup = (options: SearchCategoryStateMarkupOptions): TrustedHtml => {
    const label = resolveSearchCategoryLabel(options.category);
    const stateClassName = `search-category-state search-category-state--${options.type}`;
    if (options.type === 'loading') {
        return uiHtml`<div class="search-category glass-surface-strong" data-search-category="${uiAttr(options.category)}" data-search-category-state="${uiAttr(options.category)}"><div class="section-header">${renderSearchCategoryHeading(options.category, label, null, options.categoryLink)}</div><div class="search-category-content"><div class="${uiAttr(stateClassName)}" aria-live="polite"><span class="loading-spinner" aria-hidden="true"></span><span class="loading-text">${options.message}</span></div></div></div>`;
    }
    return uiHtml`<div class="search-category glass-surface-strong" data-search-category="${uiAttr(options.category)}" data-search-category-state="${uiAttr(options.category)}"><div class="section-header">${renderSearchCategoryHeading(options.category, label, null, options.categoryLink)}</div><div class="search-category-content"><div class="${uiAttr(stateClassName)}" aria-live="polite"><span class="search-category-state-text">${options.message}</span></div></div></div>`;
};

const studioSearchUnavailable = (): SearchCategoryStateMarkupOptions => ({
    category: 'studio',
    type: 'error',
    message: i18n.t('studio.loadFailed')
});

const studioSearchLoading = (): SearchCategoryStateMarkupOptions => ({
    category: 'studio',
    type: 'loading',
    message: i18n.t('search.status.searching')
});

export { renderSearchCategoryStateMarkup, studioSearchLoading, studioSearchUnavailable };
export type { SearchCategoryStateMarkupOptions, SearchCategoryStateType };
