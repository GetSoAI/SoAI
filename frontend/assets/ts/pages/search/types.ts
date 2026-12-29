/* SoAI - Search page public contracts [frontend/assets/ts/pages/search/types.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { SearchVisibleTab } from '@core/search/searchCategory.ts';
import type { SearchItem } from '@core/search/searchTypes.ts';

export type SearchResultsByCategory = Record<string, SearchItem[]>;

export type SearchRouteMode = 'landing' | 'results';

export interface SearchRoute {
    mode: SearchRouteMode;
    query: string;
    tab: SearchVisibleTab;
}

export interface SearchUiRefs {
    resultsContainer: HTMLElement;
    noResultsContainer: HTMLElement;
    noResultsIcon: HTMLElement;
    tabsContainer: HTMLElement;
    noResultsTitle: HTMLElement;
    noResultsMessage: HTMLElement;
}

export interface SearchLandingUiRefs {
    content: HTMLElement;
    root: HTMLElement;
    logo: HTMLElement;
    combobox: HTMLElement;
    field: HTMLElement;
    panel: HTMLElement;
    recent: HTMLElement;
    status: HTMLElement;
}
