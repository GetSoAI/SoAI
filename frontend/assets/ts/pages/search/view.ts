/* SoAI - Search page rendering [frontend/assets/ts/pages/search/view.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { toTrustedUiHtml, type TrustedHtml } from '@core/security/public.ts';
import { i18n } from '@core/i18n/index.ts';
import type { GenerateStandardHeaderOptions } from '@core/routing/pages/pagetypes/public.ts';
import { EMPTY_UI_HTML, uiHtml, uiAttr } from '@core/security/uiHtml.ts';
import type { SearchRouteMode } from '@pages/search/types.ts';

type GenerateStandardHeaderFunctionValue = (options: GenerateStandardHeaderOptions) => TrustedHtml;

export const renderSearchPageView = (dependencies: { generateStandardHeader: GenerateStandardHeaderFunctionValue; mode: SearchRouteMode }): TrustedHtml => {
    if (dependencies.mode === 'landing') {
        const shell = dependencies.generateStandardHeader({ headerPanel: 'hide', title: i18n.t('pages.search.title'), floating: true, containerClass: 'search-container search-container--landing page-scrollable', contentAreaClass: 'search-content' });
        const content = uiHtml`<div id="search-landing" class="search-landing"><div class="search-landing__panel glass-surface-strong"><div class="search-landing__brand"><img id="search-landing-logo" class="logo logo-ui search-landing__logo" data-logo-type="ui" alt="" aria-hidden="true"><h1 class="search-landing__title">${i18n.t('pages.search.title')}</h1></div><div id="search-landing-combobox" class="search-landing__column"><div id="search-landing-field"></div><div id="search-landing-suggestions" class="soai-dropdown-menu ui-recessed-surface search-suggestions search-suggestions--landing u-hidden" role="region" aria-label="${uiAttr(i18n.t('search.suggestions.label'))}"></div></div><span id="search-landing-status" class="visually-hidden" role="status"></span><div id="search-landing-recent" class="search-landing__recent"></div></div></div>`;
        return toTrustedUiHtml(shell.html.replace('<!-- Page content goes here -->', content.html));
    }
    const header = dependencies.generateStandardHeader({
        title: i18n.t('pages.search.resultsTitle'),
        description: i18n.t('search.description'),
        floating: true,
        contentAreaClass: 'page-content-area search-content',
        contentLayout: 'card-grid',
        actions: [{ type: 'search' }],
        tabs: {
            containerId: 'search-tabs-container',
            html: EMPTY_UI_HTML
        },
        responsive: {
            mobile: {
                stackActions: true,
                hideElements: []
            }
        }
    });

    const content = `
        <div id="search-results" class="search-results ui-collection-grid"></div>
        <div id="no-results" class="ui-empty-state-region u-hidden">
        <div class="ui-empty-state">
        <div class="ui-empty-state__icon" id="no-results-icon"></div>
        <h3 id="no-results-title">${i18n.t('search.noResults.emptyTitle')}</h3>
        <p id="no-results-message">${i18n.t('search.noResults.emptyMessage')}</p>
        </div>
        </div>
    `;

    return toTrustedUiHtml(header.html.replace('<!-- Page content goes here -->', content));
};
