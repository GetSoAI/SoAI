/* SoAI - Search page services service [frontend/assets/ts/pages/search/services/service.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { WebuiPermissionsUnavailableError } from '@core/access/permissionFailure.ts';
import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import { LatestRequestController, type LatestRequestRun } from '@core/concurrency/latestRequest.ts';
import { createAbortSignalScope, isAbortError } from '@core/errors/abort.ts';
import { ensureError, isErrorHttpStatus } from '@core/errors/coerce.ts';
import { i18n } from '@core/i18n/index.ts';
import { queryReferencesConversationOnly } from '@core/search/directReference.ts';
import { normalizeSearchCategory, type SearchFilter } from '@core/search/searchCategory.ts';
import { studioSearchLoading, studioSearchUnavailable, type SearchCategoryStateMarkupOptions } from '@core/search/searchCategoryStateMarkup.ts';
import { normalizeSearchDisplayQuery } from '@core/search/searchQuery.ts';
import { readSearchItemDataset, resolveSearchResultNavigation, type SearchItemDataset } from '@core/search/searchResultActivation.ts';
import type { SearchItem } from '@core/search/searchTypes.ts';
import { hasStudioRoute } from '@core/studio/presentation.ts';
import type { SearchPageServiceDependencies } from '@pages/search/services/contracts.ts';
import { SearchPageResultPresenter, resolveSearchFailureStatusCopy, type FileSearchStatus } from '@pages/search/services/resultPresenterController.ts';

type SearchResultsViewOptions = { clearBadgesWhenEmpty: boolean; updateBadges: boolean };

const isFilePreviewDataset = (dataset: SearchItemDataset): boolean => normalizeSearchCategory(dataset.type ?? '') === 'files' && dataset.fileEntryType === 'file' && Boolean(dataset.filePath);
const isPromptPreviewDataset = (dataset: SearchItemDataset): boolean => normalizeSearchCategory(dataset.type ?? '') === 'prompt' && Boolean(dataset.id);

class SearchPageService {
    readonly #dependencies: SearchPageServiceDependencies;
    readonly #requests = new LatestRequestController();
    readonly #presenter: SearchPageResultPresenter;
    #currentFilter: SearchFilter = 'all';
    #isPreparingSearch = false;
    #isSearching = false;
    #searchQuery = '';
    #primaryResults: SearchItem[] | null = null;
    #fileResults: SearchItem[] = [];
    #studioResults: SearchItem[] = [];
    #studioState: SearchCategoryStateMarkupOptions | undefined;
    #fileStatus: FileSearchStatus = 'idle';

    constructor(dependencies: SearchPageServiceDependencies) {
        this.#dependencies = dependencies;
        this.#presenter = new SearchPageResultPresenter(dependencies);
    }

    get searchQuery(): string {
        return this.#searchQuery;
    }

    cancelPendingSearch(): void {
        this.#requests.invalidate();
    }

    resetState(): void {
        this.#dependencies.navigation.cancelFilePreview();
        this.#requests.invalidate();
        this.#searchQuery = '';
        this.#currentFilter = 'all';
        this.#isPreparingSearch = false;
        this.#isSearching = false;
        this.#clearResultData();
        this.#fileStatus = 'idle';
        this.#presenter.dispose();
        this.#dependencies.view.clearTabNotifyBadges();
    }

    selectInitialFilter(filter: SearchFilter): void {
        this.#currentFilter = filter;
    }

    setSearchFilter(newFilter: SearchFilter): void {
        this.#currentFilter = newFilter;
        if (newFilter === 'recent') {
            this.#renderRecentSearches();
            return;
        }
        if (this.#primaryResults !== null || this.#studioResults.length || this.#studioState?.type === 'error') {
            this.#renderResultsView({ clearBadgesWhenEmpty: false, updateBadges: false });
            return;
        }
        if (this.#isPreparingSearch) {
            this.#dependencies.view.showInitializingMessage();
            return;
        }
        if (this.#isSearching) {
            this.#presenter.showSearchingState();
            return;
        }
        if (this.#searchQuery && this.#presenter.currentStatus) {
            this.#presenter.showStatusCopy(this.#presenter.currentStatus, false);
            return;
        }
        this.#presenter.showStatus('emptyQuery', this.#searchQuery, false);
    }

    async search(query: string, onPrimaryRendered?: () => void): Promise<void> {
        const normalizedQuery = normalizeSearchDisplayQuery(query);
        if (!normalizedQuery) {
            this.clearSearch();
            return;
        }
        this.#activateResultsFilter();

        await this.#requests.runLatest(async (latestRequest) => {
            const work = new AbortController();
            const scope = createAbortSignalScope([latestRequest.signal, work.signal]);
            const request: LatestRequestRun = { signal: scope.signal, isCurrent: () => latestRequest.isCurrent() && !scope.signal.aborted, isStale: () => latestRequest.isStale() || scope.signal.aborted };
            try {
                this.#beginSearch(normalizedQuery);
                const conversationReferenceOnly = queryReferencesConversationOnly(normalizedQuery);
                const studioSearchPlanned = !conversationReferenceOnly && hasStudioRoute();
                if (studioSearchPlanned) this.#studioState = studioSearchLoading();
                await Promise.all([this.#searchPrimary(normalizedQuery, request, !conversationReferenceOnly, onPrimaryRendered), studioSearchPlanned ? this.#searchStudio(normalizedQuery, request) : undefined]);
            } catch (error) {
                const runtimeError = ensureError(error);
                if (request.isStale()) {
                    return null;
                }
                this.#handleSearchError(runtimeError);
            } finally {
                work.abort();
                scope.cleanup();
                if (latestRequest.isCurrent()) {
                    this.#isSearching = false;
                    this.#dependencies.view.setLoadingState(this.#dependencies.view.getUiRefs().resultsContainer, false);
                }
            }
            return null;
        });
    }

    clearSearch(): void {
        this.#dependencies.navigation.cancelFilePreview();
        this.#searchQuery = '';
        this.#isPreparingSearch = false;
        this.#isSearching = false;
        this.#clearResultData();
        this.#fileStatus = 'idle';
        this.#presenter.clearStatus();
        this.#requests.invalidate();
        const ui = this.#dependencies.view.getUiRefs();
        this.#dependencies.view.setLoadingState(ui.resultsContainer, false);
        if (this.#currentFilter === 'recent') {
            this.#renderRecentSearches();
            return;
        }
        this.#presenter.showStatus('emptyQuery', this.#searchQuery, true);
    }

    handleRecentSearchSelection(item: HTMLElement): void {
        const query = item.dataset['search'];
        if (!query) {
            throw new Error('Recent search item is missing its search query');
        }
        this.#searchQuery = query;
        this.#dependencies.view.setSearchValue(query);
        this.#activateResultsFilter();
        terminateHandledPromise(this.search(query));
    }

    clearRecentSearches(): void {
        this.#dependencies.searchHistory.clearRecentSearches();
        this.#dependencies.view.setTabNotifyBadge('recent', 0);
        if (this.#currentFilter === 'recent') {
            this.#renderRecentSearches();
        } else if (this.#primaryResults !== null) {
            this.#renderResultsView({ clearBadgesWhenEmpty: false, updateBadges: false });
        }
    }

    handleSearchItemClick(itemElement: HTMLElement): void {
        terminateHandledPromise(this.#activateSearchItem(itemElement));
    }

    async #activateSearchItem(itemElement: HTMLElement): Promise<void> {
        try {
            const dataset = readSearchItemDataset(itemElement);
            const navigation = resolveSearchResultNavigation(dataset);
            if (isFilePreviewDataset(dataset) && dataset.filePath) {
                const opened = await this.#dependencies.navigation.openFilePreview(dataset.filePath);
                if (opened) {
                    return;
                }
            } else if (isPromptPreviewDataset(dataset) && dataset.id) {
                this.#dependencies.navigation.cancelFilePreview();
                const opened = await this.#dependencies.navigation.openPromptPreview(dataset.id);
                if (opened) {
                    return;
                }
            } else {
                this.#dependencies.navigation.cancelFilePreview();
            }
            if (navigation.query) {
                this.#dependencies.navigation.navigateWithQuery(navigation.route, navigation.query, { force: navigation.route === 'fileExplorer' });
                return;
            }
            this.#dependencies.navigation.navigate(navigation.route);
        } catch (error) {
            this.#dependencies.errors.reportError(ensureError(error), {
                context: 'search-result-activation',
                userMessage: i18n.t('search.errors.genericError')
            });
        }
    }

    #clearResultData(): void {
        this.#primaryResults = null;
        this.#fileResults = [];
        this.#studioResults = [];
        this.#studioState = undefined;
    }

    #beginSearch(normalizedQuery: string): void {
        this.#dependencies.navigation.cancelFilePreview();
        this.#searchQuery = normalizedQuery;
        this.#isPreparingSearch = false;
        this.#isSearching = true;
        this.#clearResultData();
        this.#fileStatus = 'idle';
        this.#presenter.clearStatus();
        this.#presenter.showSearchingState();
    }

    #showPreparingState(): void {
        this.#isPreparingSearch = true;
        this.#primaryResults = null;
        if (this.#currentFilter === 'recent') {
            this.#renderRecentSearches();
            return;
        }
        this.#dependencies.view.showInitializingMessage();
    }

    #applyPrimaryResults(normalizedQuery: string, items: SearchItem[], fileSearchPlanned: boolean): void {
        this.#dependencies.view.setLoadingState(this.#dependencies.view.getUiRefs().resultsContainer, false);
        this.#dependencies.searchHistory.addRecentSearch(normalizedQuery);
        this.#dependencies.view.setTabNotifyBadge('recent', this.#dependencies.searchHistory.getRecentSearches().length);
        this.#isPreparingSearch = false;
        this.#primaryResults = items;
        this.#fileStatus = fileSearchPlanned ? 'loading' : 'idle';
        if (this.#currentFilter === 'recent') {
            this.#renderRecentSearches();
            return;
        }
        this.#renderResultsView({ clearBadgesWhenEmpty: true, updateBadges: true });
    }

    async #searchPrimary(query: string, request: LatestRequestRun, fileSearchPlanned: boolean, onPrimaryRendered?: () => void): Promise<void> {
        const { items, searchReady } = await this.#dependencies.dataController.executeSearch(query, { signal: request.signal });
        if (request.isStale()) return;
        const isPreparingSearch = !searchReady && !items.length && !this.#studioResults.length && this.#studioState?.type !== 'error';
        if (isPreparingSearch) {
            this.#showPreparingState();
        } else {
            this.#applyPrimaryResults(query, items, fileSearchPlanned);
        }
        onPrimaryRendered?.();
        if (!isPreparingSearch && fileSearchPlanned && !request.isStale()) await this.#searchFiles(query, request);
    }

    async #searchFiles(normalizedQuery: string, request: LatestRequestRun): Promise<void> {
        try {
            const fileResults = await this.#dependencies.dataController.executeFileSearch(normalizedQuery, { signal: request.signal });
            if (request.isStale()) {
                return;
            }
            this.#fileResults = fileResults;
            this.#fileStatus = fileResults.length ? 'idle' : 'empty';
        } catch (error) {
            const runtimeError = ensureError(error);
            if (request.isStale() || isAbortError(runtimeError)) {
                return;
            }
            if (runtimeError instanceof WebuiPermissionsUnavailableError) throw runtimeError;
            this.#dependencies.errors.reportError(runtimeError, {
                context: 'perform-file-search',
                userMessage: i18n.t('search.errors.fileSearchFailed')
            });
            this.#fileResults = [];
            this.#fileStatus = 'error';
        }
        if (this.#currentFilter !== 'recent') {
            this.#renderResultsView({ clearBadgesWhenEmpty: true, updateBadges: true });
        }
    }

    async #searchStudio(query: string, request: LatestRequestRun): Promise<void> {
        if (request.isStale()) return;
        let items: SearchItem[] = [];
        try {
            ({ items } = await this.#dependencies.dataController.executeSearch(query, { studioOnly: true, signal: request.signal }));
            if (request.isStale()) return;
            this.#studioState = undefined;
        } catch (error) {
            const runtimeError = ensureError(error);
            if (request.isStale() || isAbortError(runtimeError)) return;
            if (runtimeError instanceof WebuiPermissionsUnavailableError) throw runtimeError;
            this.#studioState = studioSearchUnavailable();
        }
        this.#studioResults = items;
        if (this.#primaryResults === null) {
            if (!items.length && !this.#studioState) return;
            this.#isPreparingSearch = false;
            this.#dependencies.view.setLoadingState(this.#dependencies.view.getUiRefs().resultsContainer, false);
        }
        if (this.#currentFilter !== 'recent') this.#renderResultsView({ clearBadgesWhenEmpty: true, updateBadges: true });
    }

    #renderResultsView(options: SearchResultsViewOptions): void {
        this.#presenter.renderResultsState(
            {
                primaryResults: [...(this.#primaryResults ?? []), ...this.#studioResults],
                fileResults: this.#fileResults,
                fileStatus: this.#fileStatus,
                studioState: this.#studioState,
                currentFilter: this.#currentFilter,
                query: this.#searchQuery
            },
            options
        );
    }

    #renderRecentSearches(): void {
        this.#presenter.renderRecentSearches(this.#dependencies.searchHistory.getRecentSearches());
    }

    #activateResultsFilter(): void {
        if (this.#currentFilter === 'recent') {
            this.#currentFilter = 'all';
            this.#dependencies.view.setActiveTab('all');
        }
    }

    #handleSearchError(error: Error): void {
        this.#isPreparingSearch = false;
        const permissionFailure = error instanceof WebuiPermissionsUnavailableError;
        if (permissionFailure) {
            this.#clearResultData();
        }
        const status = resolveSearchFailureStatusCopy(isErrorHttpStatus(error, 422), permissionFailure);
        this.#dependencies.errors.reportError(error, {
            context: 'perform-search',
            userMessage: status.title
        });
        this.#presenter.showStatusCopy(status, true);
    }
}

export { SearchPageService };
