/* SoAI - Shared search suggestion sequence [frontend/assets/ts/core/search/searchSuggestions.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { WebuiPermissionsUnavailableError } from '@core/access/permissionFailure.ts';
import { isAbortError } from '@core/errors/abort.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { i18n } from '@core/i18n/index.ts';
import { queryReferencesConversationOnly } from '@core/search/directReference.ts';
import type { SearchItem } from '@core/search/searchTypes.ts';
import { studioSearchLoading, studioSearchUnavailable, type SearchCategoryStateMarkupOptions } from '@core/search/searchCategoryStateMarkup.ts';

export const SEARCH_SUGGESTION_RESULT_LIMIT = 10;
interface SearchSuggestionSources {
    searchPrimary(query: string, signal: AbortSignal): Promise<SearchItem[]>;
    searchFiles(query: string, signal: AbortSignal): Promise<SearchItem[]>;
    searchStudio?: ((query: string, signal: AbortSignal) => Promise<SearchItem[]>) | undefined;
    isSystemReady(): boolean;
}
interface SearchSuggestionPresenter {
    showResults(items: SearchItem[], state?: SearchCategoryStateMarkupOptions, extraState?: SearchCategoryStateMarkupOptions): void;
    showInitializing(): void;
    showNoResults(query: string): void;
    removeCategoryState(category: string): void;
    reportFileSearchFailure(error: Error): void;
}
export const runSearchSuggestions = async (normalizedQuery: string, { signal, isCurrent }: { signal: AbortSignal; isCurrent(): boolean }, sources: SearchSuggestionSources, presenter: SearchSuggestionPresenter): Promise<void> => {
    if (!isCurrent() || signal.aborted) return;
    const showEmpty = (): void => {
        if (!sources.isSystemReady()) presenter.showInitializing();
        else presenter.showNoResults(normalizedQuery);
    };
    if (queryReferencesConversationOnly(normalizedQuery)) {
        const primaryResults = await sources.searchPrimary(normalizedQuery, signal);
        if (!isCurrent() || signal.aborted) return;
        if (primaryResults.length) presenter.showResults(primaryResults);
        else showEmpty();
        return;
    }
    const { searchStudio } = sources;
    let primary: SearchItem[] | null = null;
    let files: SearchItem[] = [];
    let studio: SearchItem[] = [];
    let fileState: SearchCategoryStateMarkupOptions | undefined;
    let studioState = searchStudio ? studioSearchLoading() : undefined;
    let finished = false;
    const isActive = (): boolean => !finished && isCurrent() && !signal.aborted;
    const showResults = (): void => {
        const items = [...(primary ?? []), ...studio, ...files];
        const state = fileState ?? studioState;
        if (fileState && studioState) presenter.showResults(items, fileState, studioState);
        else if (state) presenter.showResults(items, state);
        else if (items.length) presenter.showResults(items);
        else if (primary !== null) showEmpty();
    };

    const settleCatalog = async (): Promise<void> => {
        const primaryResults = await sources.searchPrimary(normalizedQuery, signal);
        if (!isActive()) return;
        primary = primaryResults;
        fileState = { category: 'files', type: 'loading', message: i18n.t('search.status.searchingFiles') };
        showResults();
        if (!isActive()) return;
        try {
            const fileResults = await sources.searchFiles(normalizedQuery, signal);
            if (!isActive()) return;
            files = fileResults;
            fileState = undefined;
            if (!files.length && (primaryResults.length || studio.length || studioState)) {
                presenter.removeCategoryState('files');
                return;
            }
        } catch (error) {
            const runtimeError = ensureError(error);
            if (isAbortError(runtimeError) || !isActive()) return;
            if (runtimeError instanceof WebuiPermissionsUnavailableError) throw runtimeError;
            presenter.reportFileSearchFailure(runtimeError);
            fileState = { category: 'files', type: 'error', message: i18n.t('search.errors.fileSearchFailed') };
        }
        if (isActive()) showResults();
    };

    const settleStudio = async (): Promise<void> => {
        if (!searchStudio || !isActive()) return;
        try {
            const studioResults = await searchStudio(normalizedQuery, signal);
            if (!isActive()) return;
            studio = studioResults;
            studioState = undefined;
            if (!studio.length && (primary?.length || files.length || fileState)) {
                presenter.removeCategoryState('studio');
                return;
            }
        } catch (error) {
            const runtimeError = ensureError(error);
            if (isAbortError(runtimeError) || !isActive()) return;
            if (runtimeError instanceof WebuiPermissionsUnavailableError) throw runtimeError;
            studioState = studioSearchUnavailable();
        }
        showResults();
    };

    try {
        await Promise.all([settleCatalog(), settleStudio()]);
    } finally {
        finished = true;
    }
};
