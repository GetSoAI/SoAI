/* SoAI - Search page result presenter controller [frontend/assets/ts/pages/search/services/resultPresenterController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { renderReloadFailure, bindReloadFailure } from '@core/ui/reloadFailure.ts';
import { toTrustedUiHtml, type TrustedHtml } from '@core/security/public.ts';
import { checkerboardService, dom } from '@core/dom/dom.ts';
import { i18n } from '@core/i18n/index.ts';
import { renderSearchCategoryStateMarkup, type SearchCategoryStateMarkupOptions } from '@core/search/searchCategoryStateMarkup.ts';
import { SEARCH_MINIMUM_QUERY_LENGTH, normalizeSearchMatchQuery } from '@core/search/searchQuery.ts';
import type { SearchFilter } from '@core/search/searchCategory.ts';
import type { SearchItem } from '@core/search/searchTypes.ts';
import { EMPTY_UI_HTML, uiHtml } from '@core/security/uiHtml.ts';
import type { SearchResultsRenderInput, SearchResultsRenderOutput } from '@pages/search/controllers/renderController.ts';
import type { SearchPageServiceDependencies } from '@pages/search/services/contracts.ts';

type SearchResultsViewOptions = { clearBadgesWhenEmpty: boolean; updateBadges: boolean };
type SearchStatusType = 'emptyQuery' | 'notFound' | 'recentEmpty';
type SearchStatusCopy = { title: string; message: string; reload?: boolean };
type FileSearchStatus = 'idle' | 'loading' | 'empty' | 'error';

interface SearchPageResultsState {
    studioState?: SearchCategoryStateMarkupOptions | undefined;
    primaryResults: SearchItem[];
    fileResults: SearchItem[];
    fileStatus: FileSearchStatus;
    currentFilter: SearchFilter;
    query: string;
}

const resolveSearchStatusCopy = (statusType: SearchStatusType, query: string): SearchStatusCopy => {
    if (statusType === 'emptyQuery') {
        return {
            title: i18n.t('search.noResults.emptyTitle'),
            message: i18n.t('search.noResults.emptyMessage')
        };
    }
    if (statusType === 'notFound') {
        if (normalizeSearchMatchQuery(query).length < SEARCH_MINIMUM_QUERY_LENGTH) return { title: i18n.t('search.noResults.emptyTitle'), message: i18n.t('search.noResults.minimumCharacters', { count: SEARCH_MINIMUM_QUERY_LENGTH }) };
        return {
            title: i18n.t('search.noResults.title'),
            message: i18n.t('common.search.tryDifferentKeywords')
        };
    }
    return {
        title: i18n.t('search.recent.emptyTitle'),
        message: i18n.t('search.recent.noSearches')
    };
};

const resolveSearchFailureStatusCopy = (serviceUnavailable: boolean, permissionFailure = false): SearchStatusCopy => ({
    title: i18n.t('search.errors.searchFailed'),
    message: serviceUnavailable ? i18n.t('search.errors.serviceUnavailable') : i18n.t('search.errors.genericError'),
    ...(permissionFailure ? { reload: true } : {})
});

const renderFileStateMarkup = (fileStatus: 'loading' | 'error'): TrustedHtml =>
    renderSearchCategoryStateMarkup({
        category: 'files',
        type: fileStatus,
        message: fileStatus === 'loading' ? i18n.t('search.status.searchingFiles') : i18n.t('search.errors.fileSearchFailed')
    });

class SearchPageResultPresenter {
    readonly #dependencies: Pick<SearchPageServiceDependencies, 'view' | 'renderController' | 'searchHistory'>;
    readonly #checkerboardContainerIds = new Set<string>();
    #currentStatus: SearchStatusCopy | null = null;
    #unbindRecovery: (() => void) | null = null;

    constructor(dependencies: Pick<SearchPageServiceDependencies, 'view' | 'renderController' | 'searchHistory'>) {
        this.#dependencies = dependencies;
    }

    get currentStatus(): SearchStatusCopy | null {
        return this.#currentStatus;
    }

    clearStatus(): void {
        this.#currentStatus = null;
    }

    dispose(): void {
        this.#releaseResultResources();
        this.#currentStatus = null;
    }

    showStatus(statusType: SearchStatusType, query: string, clearBadges: boolean): void {
        this.showStatusCopy(resolveSearchStatusCopy(statusType, query), clearBadges);
    }

    showStatusCopy(status: SearchStatusCopy, clearBadges: boolean): void {
        this.#releaseResultResources();
        this.#currentStatus = status;
        if (status.reload) {
            const ui = this.#dependencies.view.getUiRefs();
            this.#dependencies.view.updateHTML(ui.resultsContainer, uiHtml`<h3>${status.title}</h3>${renderReloadFailure(status.message)}`);
            this.#dependencies.view.toggleResultsVisibility(true);
            if (clearBadges) this.#dependencies.view.clearTabNotifyBadges();
            const failure = dom.resolve('.reload-failure', ui.resultsContainer);
            if (!(failure instanceof HTMLElement)) throw new Error('Search permission failure requires recovery controls');
            this.#unbindRecovery = bindReloadFailure(failure);
            return;
        }
        this.#dependencies.view.showStatusMessage(status.title, status.message, clearBadges);
    }

    showSearchingState(): void {
        const ui = this.#dependencies.view.getUiRefs();
        this.#releaseResultResources();
        this.#dependencies.view.updateHTML(ui.resultsContainer, EMPTY_UI_HTML);
        this.#dependencies.view.setLoadingState(ui.resultsContainer, true, i18n.t('search.status.searching'));
        this.#dependencies.view.toggleResultsVisibility(true);
    }

    renderRecentSearches(recentSearches: string[]): void {
        if (recentSearches.length === 0) {
            this.showStatus('recentEmpty', '', false);
            this.#dependencies.view.setTabNotifyBadge('recent', 0);
            return;
        }
        this.#renderResultsMarkup(this.#dependencies.renderController.renderRecentSearchesMarkup(recentSearches, 'results'));
        this.#currentStatus = null;
        this.#dependencies.view.setTabNotifyBadge('recent', recentSearches.length);
        this.#dependencies.view.toggleResultsVisibility(true);
    }

    renderResultsState(state: SearchPageResultsState, options: SearchResultsViewOptions): void {
        if (state.currentFilter === 'files') {
            this.#renderFilesFilter(state, options);
            return;
        }
        const aggregateResults = [...state.primaryResults, ...state.fileResults];
        const output = this.#renderSearchResults(aggregateResults, state.currentFilter);
        if (options.updateBadges) {
            this.#updateAggregateBadges(state);
        }
        const studioState = state.currentFilter === 'all' || state.currentFilter === 'studio' ? state.studioState : undefined;
        if (studioState) {
            const fileState = state.currentFilter === 'all' && (state.fileStatus === 'loading' || state.fileStatus === 'error') ? renderFileStateMarkup(state.fileStatus) : EMPTY_UI_HTML;
            this.#renderResultsMarkup(uiHtml`${output.html}${renderSearchCategoryStateMarkup(studioState)}${fileState}`);
            return;
        }
        if (!output.hasVisibleResults && state.currentFilter === 'all' && (state.fileStatus === 'loading' || state.fileStatus === 'error')) {
            this.#renderStandaloneFileState(state, options);
            return;
        }
        if (!output.hasVisibleResults) {
            this.showStatus('notFound', state.query, aggregateResults.length === 0 ? options.clearBadgesWhenEmpty : false);
            return;
        }
        this.#renderResultsMarkup((state.fileStatus === 'loading' || state.fileStatus === 'error') && state.currentFilter === 'all' ? toTrustedUiHtml(`${output.html.html}${renderFileStateMarkup(state.fileStatus).html}`) : output.html);
    }

    #renderFilesFilter(state: SearchPageResultsState, options: SearchResultsViewOptions): void {
        if (state.fileStatus === 'loading' || state.fileStatus === 'error' || !state.fileResults.length) {
            this.#renderStandaloneFileState(state, options);
            return;
        }
        const output = this.#renderSearchResults(state.fileResults, 'files');
        if (options.updateBadges) {
            this.#updateAggregateBadges(state);
        }
        this.#renderResultsMarkup(output.html);
    }

    #renderStandaloneFileState(state: SearchPageResultsState, options: SearchResultsViewOptions): void {
        if (options.updateBadges && state.currentFilter === 'files') {
            this.#updateAggregateBadges(state);
        }
        if (state.fileStatus === 'idle' || state.fileStatus === 'empty') {
            const hasOtherResults = state.primaryResults.length > 0;
            this.showStatus('notFound', state.query, hasOtherResults ? false : options.clearBadgesWhenEmpty);
            return;
        }
        this.#renderResultsMarkup(renderFileStateMarkup(state.fileStatus));
    }

    #renderSearchResults(results: SearchItem[], currentFilter: SearchFilter): SearchResultsRenderOutput {
        const renderInput: SearchResultsRenderInput = {
            results,
            currentFilter,
            recentCount: this.#dependencies.searchHistory.getRecentSearches().length
        };
        return this.#dependencies.renderController.renderSearchResults(renderInput);
    }

    #updateAggregateBadges(state: SearchPageResultsState): void {
        this.#dependencies.view.updateTabNotifyBadges(this.#renderSearchResults([...state.primaryResults, ...state.fileResults], 'all').counts);
    }

    #renderResultsMarkup(markup: TrustedHtml): void {
        const ui = this.#dependencies.view.getUiRefs();
        this.#releaseResultResources();
        this.#dependencies.view.updateHTML(ui.resultsContainer, markup);
        for (const container of dom.resolveAll('.search-category-content', ui.resultsContainer)) {
            checkerboardService.applyCheckerboard(container, '.search-item--card');
            this.#checkerboardContainerIds.add(checkerboardService.getContainerId(container));
        }
        this.#currentStatus = null;
        this.#dependencies.view.toggleResultsVisibility(true);
    }

    #releaseResultResources(): void {
        this.#unbindRecovery?.();
        this.#unbindRecovery = null;
        for (const containerId of this.#checkerboardContainerIds) checkerboardService.disconnect(containerId);
        this.#checkerboardContainerIds.clear();
    }
}

export { SearchPageResultPresenter, resolveSearchFailureStatusCopy };
export type { FileSearchStatus, SearchPageResultsState, SearchStatusCopy };
