/* SoAI - Search page events [frontend/assets/ts/pages/search/controllers/page/events.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { resolveSearchVisibleTab } from '@core/search/searchCategory.ts';
import { normalizeSearchDisplayQuery } from '@core/search/searchQuery.ts';
import type { JsonObject } from '@core/types/jsonValues.ts';
import type { SearchRoute } from '@pages/search/types.ts';

const resolveSearchRoute = (parameters: JsonObject | null): SearchRoute => {
    const query = parameters?.['q'];
    const tab = parameters?.['tab'];
    const normalizedQuery = typeof query === 'string' ? normalizeSearchDisplayQuery(query) : '';
    return {
        mode: normalizedQuery ? 'results' : 'landing',
        query: normalizedQuery,
        tab: (typeof tab === 'string' ? resolveSearchVisibleTab(tab) : null) ?? 'all'
    };
};

export { resolveSearchRoute };
