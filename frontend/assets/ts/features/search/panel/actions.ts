/* SoAI - Search feature panel actions [frontend/assets/ts/features/search/panel/actions.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { handleApiResult } from '@core/api/apiResultHandler.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { isAbortError, throwIfAborted } from '@core/errors/abort.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { isGlobalSearchQuery, SEARCH_MINIMUM_QUERY_LENGTH, createSearchCacheKey, normalizeSearchDisplayQuery, normalizeSearchMatchQuery } from '@core/search/searchQuery.ts';
import { hasStudioRoute } from '@core/studio/presentation.ts';
import { STUDIO_READ_ACTIONS } from '@core/studio/access.ts';
import { normalizeRemoteResults } from '@core/search/searchResultNormalization.ts';
import type { SearchItem, SearchOptions } from '@core/search/searchTypes.ts';
import { collectSearchResults, mergeSearchResults } from '@features/search/panel/mappers.ts';
import type { SearchBackendState } from '@features/search/panel/state.ts';

import type { SearchExecutionContext } from '@features/search/panel/executionContext.ts';

const shouldSearchStudio = ({ grantedActions }: SearchBackendState): boolean => hasStudioRoute() && STUDIO_READ_ACTIONS.every((action) => grantedActions.has(action));

const getSearchLocalResults = (context: SearchExecutionContext, term: string): SearchItem[] => {
    return collectSearchResults(context.state.ensureSearchIndex(), term);
};

const combineSearchResults = (remoteResults: SearchItem[], localResults: SearchItem[], limit: number, options: SearchOptions = {}): SearchItem[] => {
    return mergeSearchResults(remoteResults, localResults, options.presentation === 'page' ? null : limit);
};

const resolveSearchLimitAndOptions = (limitOrOptions: number | SearchOptions, options: SearchOptions): { limit: number; options: SearchOptions } => {
    if (typeof limitOrOptions === 'number') {
        return {
            limit: limitOrOptions,
            options
        };
    }
    return {
        limit: limitOrOptions.limit ?? 10,
        options: limitOrOptions
    };
};

const fetchRemoteResults = async (context: SearchExecutionContext, query: string, limit: number, options: SearchOptions): Promise<SearchItem[]> => {
    throwIfAborted(options.signal);
    if (!isGlobalSearchQuery(query)) return [];
    const response = await handleApiResult(context.dependencies.apiClient.search(query, limit, { signal: options.signal, includeStudio: false }), {
        boundaryName: 'SearchPanel',
        silent: true,
        notifyOnError: false,
        rethrow: (error) => isAbortError(error),
        logErrors: false
    });
    throwIfAborted(options.signal);
    return normalizeRemoteResults(response).filter((item) => item.type !== 'studio');
};

const isSearchGenerationCurrent = (context: SearchExecutionContext, generation: number): boolean => context.state.isSearchGenerationActive(generation);

const searchStudio = async (context: SearchExecutionContext, query: string, limit: number, signal: SearchOptions['signal'], generation: number): Promise<SearchItem[]> => {
    if (!shouldSearchStudio(context.state) || !isGlobalSearchQuery(query)) return [];
    await context.ensureApiReady();
    throwIfAborted(signal);
    if (!isSearchGenerationCurrent(context, generation)) return [];
    const response = await context.dependencies.apiClient.search(query, limit, { signal, studioOnly: true });
    throwIfAborted(signal);
    if (!isSearchGenerationCurrent(context, generation) || !shouldSearchStudio(context.state)) return [];
    if (response.studioSearchError) throw new Error(response.studioSearchError);
    return normalizeRemoteResults(response).filter((item) => item.type === 'studio');
};

const executeRemoteSearch = async (context: SearchExecutionContext, query: string, limit: number, options: SearchOptions, cacheKey: string, generation: number): Promise<SearchItem[]> => {
    if (!isSearchGenerationCurrent(context, generation)) return [];
    throwIfAborted(options.signal);
    await context.ensureApiReady();
    throwIfAborted(options.signal);
    await context.primeDataResources();
    throwIfAborted(options.signal);
    if (!isSearchGenerationCurrent(context, generation)) return [];
    const readyBeforeSearch = context.state.isSystemReady();
    const remoteResults = await fetchRemoteResults(context, query, limit, options);
    if (!isSearchGenerationCurrent(context, generation)) return [];
    let localResults = getSearchLocalResults(context, query);
    if (!remoteResults.length && !localResults.length && !readyBeforeSearch) {
        await context.waitForSystemReady(4000);
        throwIfAborted(options.signal);
        if (!isSearchGenerationCurrent(context, generation)) return [];
        localResults = getSearchLocalResults(context, query);
    }
    const combined = combineSearchResults(remoteResults, localResults, limit, options);
    if (combined.length > 0 || readyBeforeSearch || context.state.isSystemReady()) {
        context.state.searchCache.set(cacheKey, {
            results: combined,
            timestamp: Date.now(),
            partial: remoteResults.length === 0 && !readyBeforeSearch
        });
    } else {
        context.state.searchCache.delete(cacheKey);
    }
    return combined;
};

const scheduleRemoteSearch = (context: SearchExecutionContext, query: string, limit: number, options: SearchOptions, cacheKey: string, generation: number): void => {
    if (context.state.pendingRemoteSearches.has(cacheKey)) {
        return;
    }
    const task = Promise.resolve().then(async (): Promise<void> => {
        try {
            const results = await executeRemoteSearch(context, query, limit, options, cacheKey, generation);
            if (!isSearchGenerationCurrent(context, generation)) {
                return;
            }
            context.onSearchResults(query, results);
        } catch (error) {
            const runtimeError = ensureError(error);
            if (isAbortError(runtimeError)) {
                return;
            }
            errorHandler.debug('SearchPanel', 'Deferred API search failed', runtimeError);
        } finally {
            if (context.state.pendingRemoteSearches.get(cacheKey) === task) {
                context.state.pendingRemoteSearches.delete(cacheKey);
            }
        }
    });
    context.state.pendingRemoteSearches.set(cacheKey, task);
};

const searchCatalog = async (context: SearchExecutionContext, query: string, limitOrOptions: number | SearchOptions = 10, options: SearchOptions = {}): Promise<SearchItem[]> => {
    const searchTerm = normalizeSearchMatchQuery(query);
    const remoteQuery = normalizeSearchDisplayQuery(query);
    const resolved = resolveSearchLimitAndOptions(limitOrOptions, options);
    const limit = resolved.limit;
    const resolvedOptions = resolved.options;
    const generation = context.state.getSearchGeneration();
    throwIfAborted(resolvedOptions.signal);
    if ((resolvedOptions.studioOnly || shouldSearchStudio(context.state) ? remoteQuery : searchTerm).length < SEARCH_MINIMUM_QUERY_LENGTH) return [];
    if (resolvedOptions.studioOnly) return await searchStudio(context, remoteQuery, limit, resolvedOptions.signal, generation);
    const immediate = !!resolvedOptions.immediate;
    const cacheKey = `${createSearchCacheKey(remoteQuery, limit)}::${resolvedOptions.presentation ?? 'compact'}`;
    const cached = context.state.searchCache.get(cacheKey);

    if (cached && Date.now() - cached.timestamp < context.state.cacheTimeout && (immediate || !cached.partial)) {
        if (cached.partial) {
            scheduleRemoteSearch(context, remoteQuery, limit, resolvedOptions, cacheKey, generation);
        }
        return cached.results;
    }

    const localResults = getSearchLocalResults(context, searchTerm);
    if (immediate && localResults.length > 0) {
        const combined = combineSearchResults([], localResults, limit, resolvedOptions);
        context.state.searchCache.set(cacheKey, {
            results: combined,
            timestamp: Date.now(),
            partial: true
        });
        scheduleRemoteSearch(context, remoteQuery, limit, resolvedOptions, cacheKey, generation);
        return combined;
    }

    return await executeRemoteSearch(context, remoteQuery, limit, resolvedOptions, cacheKey, generation);
};

export { searchCatalog, getSearchLocalResults, combineSearchResults };
