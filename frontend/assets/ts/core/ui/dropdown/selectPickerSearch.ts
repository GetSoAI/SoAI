/* SoAI - Search controls for standalone select menus [frontend/assets/ts/core/ui/dropdown/selectPickerSearch.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import { normalizeSearchMatchQuery } from '@core/search/searchQuery.ts';
import { createSearchFieldActions } from '@core/ui/searchField.ts';
import type { MenuOptions } from '@core/ui/dropdown/selectMenuOptions.ts';

const createSelectPickerSearch = ({ options, buttons }: MenuOptions, placeholder: string) => {
    const documentRef = options.ownerDocument;
    const menu = documentRef.createElement('div');
    menu.setAttribute('data-presence', '');
    menu.setAttribute('data-presence-atomic', '');
    const field = documentRef.createElement('div');
    field.className = 'command-menu__search searchbar-container searchbar-container--control';
    const input = documentRef.createElement('input');
    input.type = 'text';
    input.className = 'searchbar-input';
    input.autocomplete = 'off';
    input.spellcheck = false;
    input.setAttribute('role', 'combobox');
    input.setAttribute('aria-autocomplete', 'list');
    input.setAttribute('aria-expanded', 'true');
    input.setAttribute('aria-controls', 'soai-select-results');
    input.setAttribute('aria-label', placeholder);
    input.placeholder = placeholder;
    field.append(input, ...createSearchFieldActions(documentRef));
    options.className = 'command-menu__results';
    const empty = documentRef.createElement('div');
    empty.className = 'command-menu__empty';
    empty.setAttribute('role', 'status');
    empty.textContent = i18n.t('search.noResults.title');
    menu.append(field, options, empty);

    let preferred: HTMLButtonElement | null = null;
    const filter = (): void => {
        preferred = null;
        const query = normalizeSearchMatchQuery(input.value);
        let visible = false;
        for (const [option, button] of buttons) {
            const exact = query ? option.value.toLowerCase() === query : option.selected;
            const match = !query || exact || normalizeSearchMatchQuery(option.label).includes(query);
            if (match && !button.disabled && (exact || !preferred)) preferred = button;
            button.classList.toggle('u-hidden', !match);
            visible ||= match;
        }
        empty.classList.toggle('u-hidden', visible);
    };

    return { menu, input, filter, choose: () => preferred?.click() };
};

export { createSelectPickerSearch };
