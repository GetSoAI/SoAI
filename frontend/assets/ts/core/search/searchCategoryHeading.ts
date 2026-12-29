/* SoAI - Search category headings [frontend/assets/ts/core/search/searchCategoryHeading.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import type { TrustedHtml } from '@core/security/public.ts';
import { EMPTY_UI_HTML, uiAttr, uiHtml } from '@core/security/uiHtml.ts';

export interface SearchCategoryLink {
    action: string;
    getAriaLabel(category: string): string;
    icon: TrustedHtml;
}

export const renderSearchCategoryHeading = (category: string, label: string, count: number | null, link?: SearchCategoryLink): TrustedHtml => {
    if (!link) return uiHtml`<h2 class="section-title">${label}</h2>`;
    const accessibleLabel = link.getAriaLabel(category);
    return uiHtml`<h2 class="section-title"><button type="button" class="search-category-link" data-action="${uiAttr(link.action)}" data-search-category="${uiAttr(category)}" aria-label="${uiAttr(accessibleLabel)}" data-tooltip="${uiAttr(accessibleLabel)}"><span>${label}</span>${count === null ? EMPTY_UI_HTML : uiHtml`<span class="search-category-link__count">${i18n.formatNumber(count)}</span>`}${link.icon}</button></h2>`;
};
