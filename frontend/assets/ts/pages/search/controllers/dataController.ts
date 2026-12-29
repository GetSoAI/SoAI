/* SoAI - Search page data controller [frontend/assets/ts/pages/search/controllers/dataController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { SearchItem, SearchOptions } from '@core/search/searchTypes.ts';
import { SEARCH_SUGGESTION_RESULT_LIMIT } from '@core/search/searchSuggestions.ts';
import { isFunction } from '@core/typeGuards.ts';
import type { SearchComponentContract } from '@pages/search/contracts/contracts.ts';

const SEARCH_PAGE_FILE_RESULT_LIMIT = 200;

interface SearchDataControllerDependencies {
    searchComponent: SearchComponentContract;
}

interface SearchExecutionResult {
    items: SearchItem[];
    searchReady: boolean;
}

class SearchDataController {
    readonly #searchComponent: SearchComponentContract;

    constructor({ searchComponent }: SearchDataControllerDependencies) {
        this.#searchComponent = searchComponent;
    }

    isSearchReady(): boolean {
        return isFunction(this.#searchComponent.isSystemReady) ? this.#searchComponent.isSystemReady() : true;
    }

    async executeSuggestionSearch(query: string, options: SearchOptions): Promise<SearchItem[]> {
        return await this.#searchComponent.search(query, SEARCH_SUGGESTION_RESULT_LIMIT, { immediate: true, ...options });
    }

    async executeSuggestionFileSearch(query: string, signal: AbortSignal): Promise<SearchItem[]> {
        return await this.#searchComponent.searchFiles(query, SEARCH_SUGGESTION_RESULT_LIMIT, { signal });
    }

    async executeSearch(query: string, options: SearchOptions = {}): Promise<SearchExecutionResult> {
        const items = await this.#searchComponent.search(query, 20, { ...options, presentation: 'page' });
        const searchReady = this.isSearchReady();

        return {
            items,
            searchReady
        };
    }

    async executeFileSearch(query: string, options: SearchOptions = {}): Promise<SearchItem[]> {
        return await this.#searchComponent.searchFiles(query, SEARCH_PAGE_FILE_RESULT_LIMIT, options);
    }
}

export { SearchDataController };
