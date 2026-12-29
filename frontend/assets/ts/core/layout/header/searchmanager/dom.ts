/* SoAI - Shared layout search manager DOM contracts [frontend/assets/ts/core/layout/header/searchmanager/dom.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { dom } from '@core/dom/dom.ts';
import type { SearchFloatingRefs, SearchManagerHost, SearchManagerRefs } from '@core/layout/header/searchmanager/types.ts';

const REQUIRE_DOM_ERROR_CONTAINER = 'HeaderSearchManager requires container to be initialized';
const REQUIRE_DOM_ERROR_INPUT = 'HeaderSearchManager requires input to be initialized';
const REQUIRE_DOM_ERROR_BUTTON = 'HeaderSearchManager requires button to be initialized';
const REQUIRE_DOM_ERROR_DROPDOWN = 'HeaderSearchManager requires dropdown to be initialized';
const REQUIRE_DROPDOWN_ITEMS_ERROR = 'HeaderSearchManager expected search item to be an HTMLElement';

const requireSearchDom = (host: SearchManagerHost): SearchManagerRefs => {
    const container = host.getDom('searchContainer');
    const input = host.getDom('searchInput');
    const button = host.getDom('searchButton');
    const dropdown = host.getDom('searchDropdown');
    if (!(container instanceof HTMLElement)) {
        throw new Error(REQUIRE_DOM_ERROR_CONTAINER);
    }
    if (!(input instanceof HTMLInputElement)) {
        throw new Error(REQUIRE_DOM_ERROR_INPUT);
    }
    if (!(button instanceof HTMLElement)) {
        throw new Error(REQUIRE_DOM_ERROR_BUTTON);
    }
    if (!(dropdown instanceof HTMLElement)) {
        throw new Error(REQUIRE_DOM_ERROR_DROPDOWN);
    }
    return { container, input, button, dropdown };
};

const requireFloatingSearchDom = (host: SearchManagerHost): SearchFloatingRefs => {
    const backdrop = host.getDom('searchBackdrop');
    const back = host.getDom('searchBack');
    const bar = host.getDom('searchBar');
    if (!(backdrop instanceof HTMLElement)) {
        throw new Error('Header search markup is incomplete: missing search backdrop');
    }
    if (!(back instanceof HTMLElement)) {
        throw new Error('Header search markup is incomplete: missing search back button');
    }
    if (!(bar instanceof HTMLElement)) {
        throw new Error('Header search markup is incomplete: missing search bar');
    }
    return { backdrop, back, bar };
};

const collectSearchItems = (dropdown: HTMLElement): HTMLElement[] => {
    const elements = dom.resolveAll('.search-item', dropdown);
    const items: HTMLElement[] = [];
    for (const element of elements) {
        if (!(element instanceof HTMLElement)) {
            throw new Error(REQUIRE_DROPDOWN_ITEMS_ERROR);
        }
        items.push(element);
    }
    return items;
};

export { collectSearchItems, requireFloatingSearchDom, requireSearchDom };
